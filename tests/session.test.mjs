import assert from "node:assert/strict";
import test from "node:test";

globalThis.document = {
  baseURI: "https://classodyssey.example/",
  documentElement: {},
  getElementById: () => null
};

const store = new Map();
globalThis.localStorage = {
  getItem: (key) => store.get(key) ?? null,
  setItem: (key, value) => store.set(key, String(value)),
  removeItem: (key) => store.delete(key)
};

let respond;
const calls = [];
globalThis.fetch = async (url, options) => {
  calls.push({ url: String(url), options });
  return respond(url, options);
};

const session = await import("../src/session.mjs");
const ACCOUNT = { id: "account-a", username: "teacher", displayName: "Teacher", role: "teacher" };

function jsonResponse(status, payload) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => "application/json; charset=utf-8" },
    json: async () => payload
  };
}

test.beforeEach(() => {
  store.clear();
  calls.length = 0;
  respond = () => {
    throw new Error("offline");
  };
});

async function unlockWithPassword() {
  respond = () => jsonResponse(200, { ok: true });
  assert.equal((await session.verifyPassword("class-password")).ok, true);
}

test("signin stores only the current token/account and leaves the teacher gate locked", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  assert.equal((await session.signIn("teacher", "class-password")).ok, true);
  assert.deepEqual(session.getAccount(), ACCOUNT);
  assert.deepEqual(session.sessionHeaders(), { "X-Session-Token": "token-a" });
  assert.equal(session.isAdultUnlocked(), false);
  await unlockWithPassword();
  assert.equal(session.isAdultUnlocked(), true);
});

test("only a checked password opens the teacher gate, never stored data", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  assert.equal("unlockAdult" in session, false);
  store.set("classquest:adult", JSON.stringify({ accountId: ACCOUNT.id, until: Date.now() + 60 * 1000 }));
  assert.equal(session.isAdultUnlocked(), false);
  respond = () => jsonResponse(401, { error: "wrong username or password" });
  assert.equal((await session.verifyPassword("guess")).ok, false);
  assert.equal(session.isAdultUnlocked(), false);
  await unlockWithPassword();
  assert.equal(session.isAdultUnlocked(), true);
  session.lockAdult();
  assert.equal(session.isAdultUnlocked(), false);
  assert.equal(store.has("classquest:adult"), false);
});

test("offline password checks pause after five misses in a row", async (t) => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  respond = () => { throw new Error("offline"); };
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  for (let miss = 0; miss < 5; miss += 1) assert.equal((await session.verifyPassword("guess")).error, "Wrong password.");
  const paused = await session.verifyPassword("class-password");
  assert.equal(paused.ok, false);
  assert.match(paused.error, /Too many tries\. Wait 5 minutes/);
  assert.equal(session.isAdultUnlocked(), false);
  now += 5 * 60 * 1000;
  assert.deepEqual(await session.verifyPassword("class-password"), { ok: true, offline: true });
  assert.equal(session.isAdultUnlocked(), true);
});

test("a newly registered account starts with thirty minutes of teacher access", async (t) => {
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  respond = () => jsonResponse(201, { token: "new-token", account: ACCOUNT });
  assert.equal((await session.signUp({ email: "marie.dupont@example.test", password: "new-password", termsAccepted: true })).ok, true);
  assert.equal(session.unlockUntil(), now + session.TEACHER_UNLOCK_MS);
  now += session.TEACHER_UNLOCK_MS;
  assert.equal(session.isAdultUnlocked(), false);
});

test("Google unlocks the teacher console only when it creates a new account", async () => {
  respond = () => jsonResponse(200, { token: "google-new", account: ACCOUNT, created: true });
  assert.equal((await session.signInWithGoogleCode("new-code")).ok, true);
  assert.equal(session.isAdultUnlocked(), true);
  respond = () => jsonResponse(200, { token: "google-again", account: ACCOUNT, created: false });
  assert.equal((await session.signInWithGoogleCode("existing-code")).ok, true);
  assert.equal(session.isAdultUnlocked(), false);
});

test("captured session contexts prevent an old async response from clearing a newer account", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  const old = session.captureSessionContext();

  const nextAccount = { ...ACCOUNT, id: "account-b", username: "other" };
  store.set("classquest:session", JSON.stringify({ token: "token-b", account: nextAccount }));
  assert.deepEqual(session.sessionHeaders(old), { "X-Session-Token": "token-a" });
  assert.deepEqual(session.sessionHeaders(), { "X-Session-Token": "token-b" });
  assert.deepEqual(session.sessionHeaders(null), {});
  assert.equal(session.isCurrentSession(old), false);
  assert.equal(session.forgetSession(old), false);
  assert.equal(session.getAccount().id, "account-b");
});

test("signout forgets authentication but does not delete account-scoped dirty state", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  store.set("classquest:v1:account-a", JSON.stringify({ classes: [] }));
  store.set("classquest:v1:account-a:dirty", "1");
  respond = () => {
    throw new Error("offline");
  };
  await session.signOut();
  assert.equal(session.isSignedIn(), false);
  assert.ok(store.has("classquest:v1:account-a"));
  assert.equal(store.get("classquest:v1:account-a:dirty"), "1");
});

test("password validation and API failures are reported safely", async () => {
  assert.match(session.validateNewPassword("abc", "abc"), /at least 6/);
  assert.match(session.validateNewPassword("long-enough-password", "other-long-password"), /do not match/);
  assert.equal(session.validateNewPassword("valid-password", "valid-password"), "");

  respond = () => jsonResponse(401, { error: "wrong username or password" });
  const refused = await session.signIn("unknown", "wrong");
  assert.equal(refused.ok, false);
  assert.match(refused.error, /Wrong username or password/);
  assert.equal(session.isSignedIn(), false);
});

test("account operations use the same translated expired-session message", async () => {
  const { setLang, translateMessage } = await import("../src/i18n.mjs");
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  respond = () => jsonResponse(401, { error: "not signed in" });
  for (const result of [
    await session.updateSettings({ theme: "light" }),
    await session.updateProfile({ displayName: "Teacher" }),
    await session.sendSupportMessage({ category: "bug", message: "Test message" })
  ]) {
    assert.equal(result.error, session.SESSION_ENDED);
    try {
      setLang("fr");
      assert.notEqual(translateMessage(result.error), result.error);
    } finally { setLang("en"); }
  }
});

test("a wrong teacher password does not expire a valid account session", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  respond = () => jsonResponse(401, { error: "wrong username or password" });
  const wrong = await session.verifyPassword("incorrect");
  assert.equal(wrong.ok, false);
  assert.equal(wrong.expired, undefined);
  assert.equal(wrong.error, "Wrong password.");
  assert.equal(session.isSignedIn(), true);
  respond = () => jsonResponse(401, { error: "not signed in" });
  assert.equal((await session.verifyPassword("class-password")).expired, true);
});

test("teacher unlock state cannot follow a switch to another account", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  await unlockWithPassword();
  assert.equal(session.isAdultUnlocked(), true);
  store.set(session.SESSION_KEY, JSON.stringify({ token: "token-b", account: { ...ACCOUNT, id: "account-b" } }));
  assert.equal(session.isAdultUnlocked(), false);
  assert.equal(session.unlockUntil(), null);
});

test("teacher access has a fixed thirty-minute deadline", async (t) => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  let now = Date.now();
  t.mock.method(Date, "now", () => now);
  await unlockWithPassword();
  const deadline = session.unlockUntil();
  assert.equal(deadline, now + 30 * 60 * 1000);
  now += 30 * 60 * 1000 - 1;
  assert.equal(session.isAdultUnlocked(), true);
  assert.equal(session.unlockUntil(), deadline);
  now += 1;
  assert.equal(session.isAdultUnlocked(), false);
  assert.equal(session.isSignedIn(), true);
});

test("offline password checks still reject stale account contexts", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  let reject;
  respond = () => new Promise((_, no) => { reject = no; });
  const verification = session.verifyPassword("class-password");
  session.forgetSession();
  reject(new Error("offline"));
  assert.equal((await verification).stale, true);
});

test("signout returns immediately even when remote revocation never answers", async () => {
  respond = () => jsonResponse(200, { token: "token-a", account: ACCOUNT });
  await session.signIn("teacher", "class-password");
  respond = () => new Promise(() => {});
  let timer;
  try {
    await Promise.race([session.signOut(), new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error("signout waited for the network")), 100);
    })]);
    assert.equal(session.isSignedIn(), false);
  } finally { clearTimeout(timer); }
});
