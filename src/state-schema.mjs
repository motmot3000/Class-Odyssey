/** Minimal persisted shape shared by the browser and API.
 * Optional legacy fields are migrated by domain.normalizeState(). Reject broken
 * rows and duplicate identities here instead of saving a state the UI cannot use.
 */
export const isRecord = value => value !== null && typeof value === "object" && !Array.isArray(value);

/* Bounds keep a hostile or buggy client from persisting an unbounded state.
 * They are generous compared to real classroom data. */
export const MAX_CLASSES = 50;
export const MAX_PUPILS_PER_CLASS = 300;
export const MAX_NAME_LENGTH = 80;
const MAX_ID_LENGTH = 64;
const CONTROL_CHARS = /[\u0000-\u001f\u007f-\u009f]/;
// Bidirectional controls reorder how a name is displayed and can spoof the
// interface; the server strips them from account names too.
const BIDI_CHARS = /[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/;

const isShortText = (value, max = MAX_NAME_LENGTH) =>
  typeof value === "string" && value.length <= max && !CONTROL_CHARS.test(value);

// What a strict document requires of every class and pupil id; normalizeState
// replaces any other id with a fresh one.
export const isIdentifier = id => (typeof id === "string" || typeof id === "number")
  && String(id).trim() !== "" && String(id).length <= MAX_ID_LENGTH;

/* Names are bounded where they are typed, not only where they are saved: a
 * longer name used to be rejected at save time, leaving an unsaveable state
 * that the next load replaced with an empty one. */
export function cleanName(value, max = MAX_NAME_LENGTH) {
  const text = (typeof value === "string" || typeof value === "number" ? String(value) : "")
    .replace(new RegExp(BIDI_CHARS.source, "g"), "")
    .replace(new RegExp(CONTROL_CHARS.source, "g"), " ")
    .replace(/\s+/g, " ")
    .trim();
  if (text.length <= max) return text;
  let cut = text.slice(0, max);
  if (/[\ud800-\udbff]$/.test(cut)) cut = cut.slice(0, -1);
  return cut.trimEnd();
}

/* `strict` is the shape normalizeState produces and a save should carry: a
 * usable id everywhere and no bidirectional control in a name. The default
 * stays lenient so documents stored before these rules remain readable. */
export function isStateDocument(value, { strict = false } = {}) {
  if (!isRecord(value) || !Array.isArray(value.classes)) return false;
  if (value.classes.length > MAX_CLASSES) return false;
  const classIds = new Set();
  const pupilIds = new Set();
  const isName = name => isShortText(name ?? "") && !(strict && BIDI_CHARS.test(name ?? ""));
  const remember = (set, id) => {
    if (strict && !isIdentifier(id)) return false;
    if (id === undefined || id === null || id === "") return true;
    if (!["string", "number"].includes(typeof id)) return false;
    const key = String(id);
    if (key.length > MAX_ID_LENGTH) return false;
    if (set.has(key)) return false;
    set.add(key);
    return true;
  };
  // Array.from turns holes into undefined so a sparse array cannot slip through
  // `every`, which skips holes.
  return Array.from(value.classes).every(classroom => isRecord(classroom)
    && remember(classIds, classroom.id)
    && isName(classroom.name)
    && Array.isArray(classroom.pupils)
    && classroom.pupils.length <= MAX_PUPILS_PER_CLASS
    && Array.from(classroom.pupils).every(pupil => isRecord(pupil)
      && remember(pupilIds, pupil.id)
      && isName(pupil.name)));
}

/* JSON.parse accepts a nested document that JSON.stringify cannot serialise
 * (call stack). Unknown fields are allowed, so depth is bounded separately. */
export function exceedsJsonDepth(value, max = 32) {
  const seen = new Set();
  const stack = [[value, 1]];
  while (stack.length) {
    const [node, depth] = stack.pop();
    if (depth > max) return true;
    if (node === null || typeof node !== "object" || seen.has(node)) continue;
    seen.add(node);
    for (const child of Object.values(node)) stack.push([child, depth + 1]);
  }
  return false;
}
