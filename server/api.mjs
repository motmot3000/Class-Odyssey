/* File-backed accounts, sessions and revisioned classroom state.
 * Atomic writes and bounded backups protect a single Node.js writer; this
 * store does not provide cross-process locking. Game rules live in src/domain.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import { isStateDocument } from "../src/state-schema.mjs";
import { MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH } from "../src/password-policy.mjs";

const MAX_DISPLAY_NAME_LENGTH = 60;
const MAX_CLASS_NAME_LENGTH = 80;
const MAX_EMAIL_LENGTH = 160;
const SESSION_TTL_SECONDS = 14 * 24 * 60 * 60;
// Every authenticated request parses the session file: its size is the cost, so
// one account may hold only a handful of live tokens.
const MAX_SESSIONS_PER_ACCOUNT = 10;
const DEFAULT_MAX_BACKUPS = 60;
// A real classroom state is far smaller; these caps bound the disk a single
// account can use without limiting how many accounts exist.
const MAX_STATE_BYTES = 4 * 1024 * 1024;
const MAX_BACKUP_BYTES = 64 * 1024 * 1024;
// Bound scrypt's memory so a burst of hashing cannot exhaust the container.
const SCRYPT_OPTIONS = { maxmem: 64 * 1024 * 1024 };
const scrypt = promisify(crypto.scrypt);

export const DEFAULT_SETTINGS = Object.freeze({ language: null, theme: null, onboarding: Object.freeze({ completed: false, step: 0 }) });

/* Account settings are additive: missing or invalid values fall back to the
 * neutral defaults so legacy accounts and partial updates stay renderable. */
export function settingsWithDefaults(settings) {
  const source = settings && typeof settings === "object" && !Array.isArray(settings) ? settings : {};
  const onboarding = source.onboarding && typeof source.onboarding === "object" && !Array.isArray(source.onboarding)
    ? source.onboarding
    : {};
  return {
    language: source.language === "fr" || source.language === "en" ? source.language : null,
    theme: source.theme === "light" || source.theme === "dark" ? source.theme : null,
    onboarding: {
      completed: Boolean(onboarding.completed),
      step: Number.isSafeInteger(onboarding.step) && onboarding.step >= 0 ? onboarding.step : 0
    }
  };
}

// Two spellings of the same address must reach the same account: NFKC folds
// full-width and compatibility forms, and the invisible characters a copy and
// paste leaves behind are dropped before any comparison or storage.
const INVISIBLE_IDENTITY_CHARS = /[\u00ad\u180e\u200b-\u200f\u2060-\u2064\ufeff]/g;
function normalizeIdentity(value) {
  return String(value ?? "").normalize("NFKC").replace(INVISIBLE_IDENTITY_CHARS, "").trim();
}
const normalizeUsername = (username) => normalizeIdentity(username).toLowerCase();
const normalizeEmail = (email) => normalizeIdentity(email).toLowerCase();

function emailProblem(email) {
  const value = normalizeEmail(email);
  if (!value) return "an email address is required";
  if (value.length > MAX_EMAIL_LENGTH) return "the email address is too long";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) return "the email address is not valid";
  return null;
}

function emptyState() {
  return {
    revision: 0,
    activeClassId: null,
    selectedPupilId: null,
    selectMode: false,
    selectedPupilIds: [],
    classes: [],
    events: []
  };
}

export function createApi({ dataDir, founderUsername, founderPassword, maxBackups = DEFAULT_MAX_BACKUPS }) {
  if (!Number.isSafeInteger(maxBackups) || maxBackups < 0) {
    throw new Error("MAX_BACKUPS must be a non-negative safe integer");
  }
  const accountsFile = path.join(dataDir, "accounts.json");
  const sessionsFile = path.join(dataDir, "sessions.json");
  const accountBackupsDir = path.join(dataDir, "account-backups");

  const ensureDir = (directory) => fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
  const accountDirectory = (accountId) => {
    if (!/^[0-9a-f]{24}$/.test(accountId)) throw new Error("bad account id");
    return path.join(dataDir, "accounts", accountId);
  };

  function readJsonFile(file) {
    try {
      return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
      return null;
    }
  }

  function writeJsonAtomic(file, data) {
    ensureDir(path.dirname(file));
    const tmp = `${file}.tmp-${process.pid}-${crypto.randomBytes(6).toString("hex")}`;
    try {
      fs.writeFileSync(tmp, `${JSON.stringify(data, null, 2)}\n`, { encoding: "utf8", mode: 0o600 });
      fs.renameSync(tmp, file);
    } finally {
      if (fs.existsSync(tmp)) fs.rmSync(tmp);
    }
  }

  /* Newest first. The name carries a millisecond timestamp, but two writes in
   * the same millisecond are ordered by a random suffix, so sorting by name
   * could restore an older snapshot and prune the newest one. The mtime is
   * monotonic; the name only breaks exact ties. */
  function backupFiles(directory, prefix = "state-") {
    if (!fs.existsSync(directory)) return [];
    return fs.readdirSync(directory)
      .filter((name) => name.startsWith(prefix) && name.endsWith(".json"))
      .map((name) => {
        const file = path.join(directory, name);
        let mtime = 0;
        try { mtime = fs.statSync(file).mtimeMs; } catch { /* keep 0 */ }
        return { file, name, mtime };
      })
      .sort((left, right) => right.mtime - left.mtime || right.name.localeCompare(left.name))
      .map((entry) => entry.file);
  }

  function timestampedName(prefix) {
    const stamp = new Date().toISOString().replace(/[:.]/g, "-");
    return `${prefix}${stamp}-${crypto.randomBytes(3).toString("hex")}.json`;
  }

  function pruneBackups(directory, prefix) {
    const files = backupFiles(directory, prefix).reverse(); // oldest first
    while (files.length > maxBackups) fs.rmSync(files.shift());
    // Cap total backup bytes as well, so one large state cannot grow the disk
    // without bound even while staying under the version count.
    let total = 0;
    for (const file of files) {
      try { total += fs.statSync(file).size; } catch { /* skip unreadable */ }
    }
    while (files.length && total > MAX_BACKUP_BYTES) {
      const oldest = files.shift();
      try { total -= fs.statSync(oldest).size; } catch { /* skip unreadable */ }
      fs.rmSync(oldest);
    }
  }

  // The founder name is reserved: it identifies the operator account, so it
  // must not be handed to a later sign-up once the account has been renamed.
  const isFounderUsername = (username) =>
    Boolean(founderUsername) && normalizeUsername(username) === normalizeUsername(founderUsername);

  function usernameProblem(username) {
    return /^[a-z0-9][a-z0-9._-]{2,31}$/.test(username)
      ? null
      : "the username needs 3 to 32 characters: letters, digits, dot, dash or underscore";
  }

  function passwordProblem(password) {
    if (String(password).trim().length < MIN_PASSWORD_LENGTH) {
      return `the password needs at least ${MIN_PASSWORD_LENGTH} characters`;
    }
    if (String(password).length > MAX_PASSWORD_LENGTH) return "the password is too long";
    return null;
  }

  async function hashPassword(password) {
    const salt = crypto.randomBytes(16);
    const derived = await scrypt(String(password), salt, 32, SCRYPT_OPTIONS);
    return `scrypt$${salt.toString("hex")}$${derived.toString("hex")}`;
  }

  // Startup-only: the founder hash is computed once, before the server accepts
  // requests, so a synchronous derivation here never blocks a live event loop.
  function hashPasswordSync(password) {
    const salt = crypto.randomBytes(16);
    const derived = crypto.scryptSync(String(password), salt, 32, SCRYPT_OPTIONS);
    return `scrypt$${salt.toString("hex")}$${derived.toString("hex")}`;
  }

  async function passwordMatches(password, hash) {
    const [scheme, saltHex, expectedHex] = String(hash || "").split("$");
    if (scheme !== "scrypt" || !/^[0-9a-f]{32}$/.test(saltHex) || !/^[0-9a-f]{64}$/.test(expectedHex)) return false;
    const expected = Buffer.from(expectedHex, "hex");
    const actual = await scrypt(String(password), Buffer.from(saltHex, "hex"), 32, SCRYPT_OPTIONS);
    return actual.length === expected.length && crypto.timingSafeEqual(actual, expected);
  }

  function buildAccount(username, displayName, role, hash, email = "") {
    const now = new Date().toISOString();
    return {
      id: crypto.randomBytes(12).toString("hex"),
      username,
      email: String(email || "").trim(),
      displayName,
      role,
      hash,
      createdAt: now,
      updatedAt: now,
      lastLoginAt: null,
      recentAccesses: [],
      status: "active",
      terms: null,
      settings: settingsWithDefaults(null)
    };
  }

  async function newAccount(username, displayName, password, role = "teacher", email = "") {
    return buildAccount(username, displayName, role, await hashPassword(password), email);
  }

  function validAccountsIndex(index) {
    return index && typeof index === "object" && index.accounts && typeof index.accounts === "object" && !Array.isArray(index.accounts)
      && Object.entries(index.accounts).every(([id, account]) => account && typeof account === "object"
        && account.id === id && /^[0-9a-f]{24}$/.test(id)
        && typeof account.username === "string" && typeof account.hash === "string");
  }

  function readAccounts() {
    const current = readJsonFile(accountsFile);
    if (validAccountsIndex(current)) return current;
    for (const backup of backupFiles(accountBackupsDir, "accounts-")) {
      const recovered = readJsonFile(backup);
      if (validAccountsIndex(recovered)) {
        console.warn(`Recovered account index from backup: ${backup}`);
        return recovered;
      }
    }
    if (fs.existsSync(accountsFile)) throw new Error("account index is corrupt and no backup is usable");
    return { accounts: {} };
  }

  function writeAccounts(index, { backup = true } = {}) {
    if (!validAccountsIndex(index)) throw new Error("invalid account index");
    writeJsonAtomic(accountsFile, index);
    if (backup) {
      ensureDir(accountBackupsDir);
      fs.copyFileSync(accountsFile, path.join(accountBackupsDir, timestampedName("accounts-")));
      pruneBackups(accountBackupsDir, "accounts-");
    }
  }

  const findByUsername = (index, username) => {
    const wanted = normalizeUsername(username);
    return Object.values(index.accounts).find((account) => normalizeUsername(account.username) === wanted) || null;
  };

  // An account without an address (the founder seeded from the environment) is
  // never the answer: an empty query used to match it, so a reset request with
  // no email addressed the admin account.
  const findByEmail = (index, email) => {
    const wanted = normalizeEmail(email);
    if (!wanted) return null;
    return Object.values(index.accounts).find((account) => normalizeEmail(account.email) === wanted) || null;
  };

  // Accounts identify themselves by email; the username used for storage and
  // state folders is derived once from the address so users type only the
  // email and a password.
  function usernameFromEmail(email) {
    const local = normalizeEmail(email).split("@")[0]
      .replace(/[^a-z0-9._-]/g, "_")
      .replace(/^[._-]+/, "")
      .replace(/[._-]+$/, "");
    if (/^[a-z0-9][a-z0-9._-]{2,31}$/.test(local)) return local;
    const padded = `teacher-${local}`.slice(0, 32).replace(/[^a-z0-9._-]$/, "");
    if (/^[a-z0-9][a-z0-9._-]{2,31}$/.test(padded)) return padded;
    return `teacher-${crypto.randomBytes(4).toString("hex")}`;
  }

  function parseStateFile(file) {
    const state = readJsonFile(file);
    if (!isStateDocument(state)) {
      throw new Error("not a Class Odyssey state");
    }
    // A revision must stay exactly representable: past 2^53 the next increment
    // would read back as 0 and a stale client could then overwrite the state.
    const raw = Number.isSafeInteger(state.revision) && state.revision >= 0 ? state.revision : 0;
    return { ...state, revision: Math.min(raw, Number.MAX_SAFE_INTEGER - 1) };
  }

  function readState(directory) {
    const stateFile = path.join(directory, "state.json");
    if (fs.existsSync(stateFile)) {
      try {
        return parseStateFile(stateFile);
      } catch {
        // Fall through to this account's backups.
      }
    }
    const backups = backupFiles(path.join(directory, "backups"));
    for (const [index, backup] of backups.entries()) {
      try {
        console.warn(`Recovered classroom state from backup ${path.basename(backup)} (state.json unusable)`);
        return parseStateFile(backup);
      } catch {
        // Try the next older backup.
      }
      if (index === backups.length - 1) console.error(`No usable classroom state in ${directory}`);
    }
    if (!backups.length && fs.existsSync(path.join(directory, "state.json"))) {
      console.error(`Classroom state is unreadable and has no backup in ${directory}`);
    }
    return null;
  }

  function writeState(directory, state, { backup = true } = {}) {
    const backupDir = path.join(directory, "backups");
    const stateFile = path.join(directory, "state.json");
    ensureDir(backupDir);
    if (backup && fs.existsSync(stateFile)) {
      // Never archive a file that is not a valid state: a corrupted state.json
      // would otherwise be copied on every failed write.
      let usable = false;
      try { parseStateFile(stateFile); usable = true; } catch { usable = false; }
      if (usable) fs.copyFileSync(stateFile, path.join(backupDir, timestampedName("state-")));
    }
    try {
      writeJsonAtomic(stateFile, state);
    } finally {
      // The cap must hold even when the write fails: a failing client could
      // otherwise grow the backup folder without bound.
      if (backup) pruneBackups(backupDir, "state-");
    }
  }

  /* Every account-index mutation must run here, after the last await of the
   * request. Reading the index before an await and writing it afterwards would
   * replace the whole file with a stale copy: a concurrent sign-up disappears,
   * a suspension is undone and a revoked token comes back. The read and the
   * write happen without an await in between, so no other request can slip in. */
  function updateAccounts(mutate, options) {
    const index = readAccounts();
    const before = JSON.stringify(index);
    const result = mutate(index);
    // A refused or no-op mutation must not rewrite the file and burn a backup:
    // a signed-in client could otherwise turn every 400 into a disk write.
    if (JSON.stringify(index) !== before) writeAccounts(index, options);
    return result;
  }

  function createAccountWithState(account, state = emptyState()) {
    const directory = accountDirectory(account.id);
    if (fs.existsSync(directory)) throw new Error("account directory already exists");
    ensureDir(path.join(directory, "backups"));
    try {
      writeState(directory, state, { backup: false });
      const conflict = updateAccounts((index) => {
        if (findByUsername(index, account.username) || findByEmail(index, account.email)) return true;
        index.accounts[account.id] = account;
        return false;
      });
      if (conflict) {
        fs.rmSync(directory, { recursive: true, force: true });
        return false;
      }
      return true;
    } catch (error) {
      if (!readAccounts().accounts[account.id]) fs.rmSync(directory, { recursive: true, force: true });
      throw error;
    }
  }

  function deleteAccount(accountId) {
    // Commit the deletion before removing files: an interrupted cleanup cannot
    // make a removed account usable again through a live session.
    updateAccounts((index) => { delete index.accounts[accountId]; }, { backup: false });
    revokeAccountTokens(accountId);
    // Old account-index snapshots include the removed account's personal data.
    for (const file of backupFiles(accountBackupsDir, "accounts-")) fs.rmSync(file);
    fs.rmSync(accountDirectory(accountId), { recursive: true, force: true });
    updateAccounts(() => {}, {});
  }

  function bootstrapAccounts() {
    if (fs.existsSync(accountsFile) || backupFiles(accountBackupsDir, "accounts-").length) {
      const needsRestore = !validAccountsIndex(readJsonFile(accountsFile));
      const index = readAccounts();
      const founder = normalizeUsername(founderUsername);
      // The admin role is anchored on the account, not on a name: a teacher can
      // change the email, which rewrites the username, and the freed name must
      // never grant admin to whoever registers it next.
      const hasFounder = Object.values(index.accounts).some((account) => account.founder === true);
      let changed = false;
      for (const [id, account] of Object.entries(index.accounts)) {
        const isFounder = account.founder === true || (!hasFounder && Boolean(founder) && account.username === founder);
        const role = isFounder ? "admin" : (account.role || "teacher");
        const email = typeof account.email === "string" ? account.email : "";
        // Backfill settings and email on legacy accounts without touching data.
        const settings = account.settings === undefined ? settingsWithDefaults(null) : account.settings;
        if (role !== account.role || email !== account.email || settings !== account.settings || (isFounder && !account.founder)) {
          index.accounts[id] = { ...account, role, email, settings, ...(isFounder ? { founder: true } : {}) };
          changed = true;
        }
      }
      if (changed || needsRestore) writeAccounts(index);
      return;
    }
    const username = normalizeUsername(founderUsername);
    if (!founderUsername || !founderPassword) {
      throw new Error("FOUNDER_USERNAME and FOUNDER_PASSWORD are required for first initialization");
    }
    const problem = usernameProblem(username) || passwordProblem(founderPassword);
    if (problem) throw new Error(`invalid founder credentials: ${problem}`);

    ensureDir(dataDir);
    const account = buildAccount(username, `Classes de ${username}`, "admin", hashPasswordSync(founderPassword));
    const directory = accountDirectory(account.id);
    ensureDir(path.join(directory, "backups"));
    const legacyState = path.join(dataDir, "state.json");
    try {
      let state = emptyState();
      if (fs.existsSync(legacyState)) {
        try {
          state = parseStateFile(legacyState);
        } catch (error) {
          // A corrupt legacy file must not make every start fail: keep it
          // aside so the operator can inspect it.
          const aside = path.join(dataDir, `state.json.unusable-${Date.now()}`);
          try { fs.renameSync(legacyState, aside); } catch { /* keep going */ }
          console.error(`Legacy classroom state is unusable (${error.message}); kept as ${path.basename(aside)}`);
        }
      }
      writeState(directory, state, { backup: false });
      // accounts.json is the initialization commit point.
      writeAccounts({ accounts: { [account.id]: account } }, { backup: false });
      if (fs.existsSync(legacyState)) {
        let migrated = path.join(dataDir, "state.json.migrated");
        if (fs.existsSync(migrated)) migrated = path.join(dataDir, `state.json.migrated-${Date.now()}`);
        fs.renameSync(legacyState, migrated);
      }
    } catch (error) {
      if (!fs.existsSync(accountsFile)) fs.rmSync(directory, { recursive: true, force: true });
      throw error;
    }
  }

  /* Password recovery uses a short numeric code, single use and time limited.
   * Only its hash is stored, salted with the account id. */
  const generateResetCode = () => String(crypto.randomInt(0, 1_000_000)).padStart(6, "0");
  const resetCodeKey = (code, accountId) => crypto.createHash("sha256").update(`${accountId}:${code}`).digest("hex");

  const tokenKey = (token) => crypto.createHash("sha256").update(String(token)).digest("hex");
  const readSessions = () => {
    const sessions = readJsonFile(sessionsFile);
    return sessions && typeof sessions === "object" && !Array.isArray(sessions) ? sessions : {};
  };
  const writeSessions = (sessions) => writeJsonAtomic(sessionsFile, sessions);

  function liveSessions() {
    const now = Math.floor(Date.now() / 1000);
    return Object.fromEntries(Object.entries(readSessions()).filter(([, session]) => session
      && typeof session.accountId === "string" && Number.isFinite(Number(session.expiresAt))
      && Number(session.expiresAt) > now));
  }

  /* Every authenticated request parses this file, so it must not grow without
   * bound: one account keeps at most MAX_SESSIONS_PER_ACCOUNT live tokens, the
   * oldest going first. A teacher who signs in on every device still fits. */
  function capAccountSessions(sessions, accountId, keepKey = null) {
    const mine = Object.entries(sessions)
      .filter(([key, session]) => session.accountId === accountId && key !== keepKey)
      .sort((a, b) => Date.parse(a[1].createdAt || 0) - Date.parse(b[1].createdAt || 0));
    const excess = mine.length - (MAX_SESSIONS_PER_ACCOUNT - (keepKey ? 1 : 0));
    for (let index = 0; index < excess; index += 1) delete sessions[mine[index][0]];
  }

  /* The token goes to the page; `bind` goes to an HttpOnly cookie that scripts
   * cannot read. A token copied out of the page is refused without it. */
  function issueToken(accountId, method = "password") {
    const token = crypto.randomBytes(32).toString("base64url");
    const bind = crypto.randomBytes(32).toString("base64url");
    const now = Math.floor(Date.now() / 1000);
    const sessions = liveSessions();
    const key = tokenKey(token);
    sessions[key] = {
      accountId,
      authMethod: method,
      bindHash: tokenKey(bind),
      createdAt: new Date().toISOString(),
      expiresAt: now + SESSION_TTL_SECONDS
    };
    capAccountSessions(sessions, accountId, key);
    writeSessions(sessions);
    return { token, bind };
  }

  // Sessions created before the cookie existed have no bindHash: they stay
  // valid until their own expiry, at most SESSION_TTL_SECONDS.
  function bindMatches(session, bind) {
    if (typeof session.bindHash !== "string") return true;
    const expected = Buffer.from(session.bindHash, "hex");
    const actual = Buffer.from(tokenKey(bind || ""), "hex");
    return expected.length === actual.length && crypto.timingSafeEqual(expected, actual);
  }

  function revokeToken(token) {
    if (!token) return;
    const sessions = liveSessions();
    delete sessions[tokenKey(token)];
    writeSessions(sessions);
  }

  function revokeAccountTokens(accountId, keepToken = null) {
    const keepKey = keepToken ? tokenKey(keepToken) : null;
    const sessions = Object.fromEntries(
      Object.entries(liveSessions()).filter(([key, session]) => session.accountId !== accountId || key === keepKey)
    );
    writeSessions(sessions);
  }

  function sessionFor(token, bind = "") {
    if (!token) return null;
    const session = liveSessions()[tokenKey(token)];
    if (!session || !bindMatches(session, bind)) return null;
    const account = readAccounts().accounts[session.accountId];
    return account && account.status !== "suspended" ? { account, token, authMethod: session.authMethod || "password", createdAt: session.createdAt } : null;
  }

  function activeSessionCounts() {
    const counts = {};
    for (const session of Object.values(liveSessions())) counts[session.accountId] = (counts[session.accountId] || 0) + 1;
    return counts;
  }

  const publicAccount = (account) => ({
    id: account.id,
    username: account.username,
    email: account.email || "",
    displayName: account.displayName,
    role: account.role || "teacher",
    googleOnly: account.googleOnly === true,
    teacherPasswordSetupRequired: account.teacherPasswordSetupRequired === true,
    createdAt: account.createdAt,
    lastLoginAt: account.lastLoginAt || null,
    terms: account.terms && typeof account.terms === "object" && account.terms.acceptedAt
      ? { acceptedAt: account.terms.acceptedAt, version: account.terms.version || null }
      : null,
    settings: settingsWithDefaults(account.settings)
  });

  return {
    bootstrapAccounts,
    accountDirectory,
    readAccounts,
    writeAccounts,
    updateAccounts,
    createAccountWithState,
    deleteAccount,
    writeState,
    readState,
    findByUsername,
    findByEmail,
    usernameFromEmail,
    normalizeIdentity,
    normalizeUsername,
    normalizeEmail,
    isFounderUsername,
    usernameProblem,
    passwordProblem,
    passwordMatches,
    hashPassword,
    generateResetCode,
    resetCodeKey,
    newAccount,
    issueToken,
    revokeToken,
    revokeAccountTokens,
    sessionFor,
    activeSessionCounts,
    publicAccount,
    settingsWithDefaults,
    emailProblem,
    emptyState,
    ensureDir,
    limits: { MAX_DISPLAY_NAME_LENGTH, MAX_CLASS_NAME_LENGTH, MAX_EMAIL_LENGTH, MAX_STATE_BYTES, SESSION_TTL_SECONDS }
  };
}
