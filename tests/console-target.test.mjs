import test from "node:test";
import assert from "node:assert/strict";
import { gearOf } from "../src/ui.mjs";
import { renderConsole } from "../src/views/console.mjs";
import { createInitialState, getCurrentClass, normalizeState } from "../src/domain.mjs";

const state = normalizeState(createInitialState({ samples: true }));
const classroom = getCurrentClass(state);
const ids = classroom.pupils.map((pupil) => pupil.id);
const ui = { xpAmount: 50, coinAmount: 10, openPanels: new Set() };
const selectedOptions = (targets) => {
  const html = renderConsole({ classroom, ui, targets, focused: null, canUndo: false, events: [], armedReset: false, unlockedUntil: 0, account: { username: "teacher" } });
  const select = html.match(/<select id="teacher-target"[\s\S]*?<\/select>/)[0];
  return [...select.matchAll(/<option value="([^"]*)"([^>]*)>/g)].filter(([, , attrs]) => /\bselected\b/.test(attrs)).map(([, value, attrs]) => ({ value, disabled: /\bdisabled\b/.test(attrs) }));
};

test("the target menu shows the whole class when every pupil is selected", () => {
  assert.deepEqual(selectedOptions(ids), [{ value: "*", disabled: false }]);
});

test("the target menu names a group instead of one of its pupils", () => {
  assert.deepEqual(selectedOptions(ids.slice(0, 2)), [{ value: "", disabled: true }]);
});

test("the target menu selects a single pupil or nobody", () => {
  assert.deepEqual(selectedOptions([ids[1]]), [{ value: ids[1], disabled: false }]);
  assert.deepEqual(selectedOptions([]), [{ value: "", disabled: false }]);
});

test("the teacher hero sheet lists every equipment slot of the dressing room", () => {
  assert.equal(gearOf(classroom.pupils[0]).length, 11);
  assert.ok(gearOf(classroom.pupils[0]).every(([label, value]) => label && value));
});
