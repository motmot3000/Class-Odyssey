import assert from "node:assert/strict";
import test from "node:test";
import {
  addClass,
  addPupil,
  awardMoney,
  changeHp,
  changeHpMany,
  createClass,
  createInitialState,
  getCurrentClass,
  getPupilById,
  normalizeState,
  purchaseItem,
  renamePupil,
  SHOP_ITEMS,
  stateNeedsRepair
} from "../src/domain.mjs";
import { cleanName, isStateDocument, MAX_NAME_LENGTH } from "../src/state-schema.mjs";

const strict = (state) => isStateDocument(state, { strict: true });
const copy = (value) => JSON.parse(JSON.stringify(value));
const BIDI_CONTROLS = ["\u202a", "\u202b", "\u202c", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069", "\u200e", "\u200f", "\u061c"];

test("one damaged name or entry is repaired instead of emptying the saved classroom", () => {
  const saved = createInitialState();
  const [first, second] = saved.classes[0].pupils;
  const raw = copy(saved);
  raw.classes[0].pupils[0].name = "x".repeat(200);
  raw.classes[0].pupils[1].name = "Ada\tLovelace";
  raw.classes[0].pupils.push(null, "not a pupil");
  raw.classes[1].name = "8P\u0000";
  raw.classes.push(42);
  assert.equal(isStateDocument(raw), false);
  assert.equal(stateNeedsRepair(raw), true);

  const state = normalizeState(raw);
  assert.deepEqual(state.classes.map((classroom) => classroom.pupils.length), [4, 4]);
  assert.equal(getPupilById(state, first.id).name, "x".repeat(MAX_NAME_LENGTH));
  assert.equal(getPupilById(state, first.id).xp, first.xp, "progress survives the repair");
  assert.equal(getPupilById(state, second.id).name, "Ada Lovelace");
  assert.equal(state.classes[1].name, "8P");
  assert.ok(strict(state), "the repaired state can be saved");
  assert.equal(stateNeedsRepair(state), false);
  assert.deepEqual(normalizeState(copy(state)).classes, state.classes, "a second load changes nothing");
});

test("only a value that is not a state document at all loads an empty classroom", () => {
  for (const raw of [null, "classes", 42, [], {}, { classes: "7P" }]) {
    const state = normalizeState(raw);
    assert.deepEqual(state.classes, []);
    assert.equal(state.activeClassId, null);
    assert.equal(stateNeedsRepair(raw), true);
  }
  assert.equal(stateNeedsRepair(createInitialState()), false);
});

test("over the caps, the first classes and pupils are kept instead of none", () => {
  const raw = { classes: Array.from({ length: 52 }, (_, index) => ({ id: `c${index}`, name: `C${index}`, pupils: [] })) };
  raw.classes[0].pupils = Array.from({ length: 301 }, (_, index) => ({ id: `p${index}`, name: `P${index}` }));
  const state = normalizeState(raw);
  assert.equal(state.classes.length, 50);
  assert.equal(state.classes.at(-1).id, "c49");
  assert.equal(state.classes[0].pupils.length, 300);
  assert.equal(state.classes[0].pupils.at(-1).id, "p299");
  assert.ok(strict(state));
});

test("missing, blank, oversized and repeated ids get fresh unique ones without losing a pupil", () => {
  const state = normalizeState({
    classes: [
      { id: "", name: "A", pupils: [{ id: "", name: "P1" }, { id: "", name: "P2" }, { name: "P3" }] },
      { id: "a".repeat(65), name: "B", pupils: [{ id: "same", name: "P4" }, { id: { nested: true }, name: "P5" }] },
      { id: "c", name: "C", pupils: [{ id: "same", name: "P6" }, { id: 7, name: "P7" }, { id: "   ", name: "P8" }] }
    ]
  });
  const classIds = state.classes.map((classroom) => classroom.id);
  const pupilIds = state.classes.flatMap((classroom) => classroom.pupils.map((pupil) => pupil.id));
  assert.equal(new Set(classIds).size, 3);
  assert.equal(new Set(pupilIds).size, 8);
  assert.ok([...classIds, ...pupilIds].every((id) => typeof id === "string" && id.trim() !== "" && id.length <= 64));
  assert.equal(getPupilById(state, "same").name, "P4", "the first holder keeps its id");
  assert.equal(getPupilById(state, "7").name, "P7");
  assert.equal(state.classes[2].id, "c");
  assert.ok(strict(state));
});

test("a strict document refuses empty ids that a lenient read of stored data accepts", () => {
  for (const id of ["", "   ", undefined, null]) {
    const stored = { classes: [{ id: "a", name: "A", pupils: [{ id, name: "Ada" }] }] };
    assert.equal(isStateDocument(stored), true, `stored id ${JSON.stringify(id)} stays readable`);
    assert.equal(strict(stored), false, `id ${JSON.stringify(id)} is refused in a save`);
    assert.ok(strict(normalizeState(stored)));
  }
  assert.equal(strict({ classes: [{ name: "A", pupils: [] }] }), false);
  const twins = { classes: [{ id: "a", name: "A", pupils: [{ id: "", name: "P1" }, { id: "", name: "P2" }] }] };
  assert.equal(new Set(normalizeState(twins).classes[0].pupils.map((pupil) => pupil.id)).size, 2);
  assert.ok(strict(createInitialState()));
});

test("bidirectional controls are removed from names and refused by strict documents", () => {
  for (const control of BIDI_CONTROLS) {
    assert.equal(cleanName(`Ma${control}ria`), "Maria", `U+${control.codePointAt(0).toString(16)}`);
  }
  let state = createClass(createInitialState({ samples: false }), { name: "7P\u202e" });
  state = addPupil(state, state.activeClassId, { name: "\u2067Ada\u2069" });
  const pupil = getCurrentClass(state).pupils[0];
  assert.equal(getCurrentClass(state).name, "7P");
  assert.equal(pupil.name, "Ada");
  state = renamePupil(state, pupil.id, "Ada\u200f Lovelace");
  assert.equal(getPupilById(state, pupil.id).name, "Ada Lovelace");
  state = addClass(state, "\u061c8P");
  assert.equal(state.classes.at(-1).name, "8P");
  assert.ok(strict(state));

  const stored = { classes: [{ id: "c", name: "7P\u202e", pupils: [{ id: "p", name: "Ma\u202eria" }] }] };
  assert.equal(isStateDocument(stored), true, "a stored name with a bidi control stays readable");
  assert.equal(strict(stored), false, "a save carrying it is refused");
  const repaired = normalizeState(stored);
  assert.equal(repaired.classes[0].name, "7P");
  assert.equal(getPupilById(repaired, "p").name, "Maria");
  assert.ok(strict(repaired), "so the repaired state can be saved again");
});

test("cleanName replaces every control character, not only the first one", () => {
  assert.equal(cleanName("a\u0001b\u0001c\nd"), "a b c d");
  let state = createClass(createInitialState({ samples: false }), { name: "7P" });
  state = addPupil(state, state.activeClassId, { name: "Ada\u0001Love\u0001lace" });
  assert.equal(getCurrentClass(state).pupils[0].name, "Ada Love lace");
  assert.ok(strict(state), "a second control character used to make the state unsaveable");
});

test("loading keeps the twenty most recent custom orders, with notes bounded like the order form", () => {
  const raw = createInitialState();
  const pupilId = raw.classes[0].pupils[0].id;
  raw.classes[0].pupils[0].customOrders = Array.from({ length: 5000 }, (_, index) => ({
    id: `order-${index}`,
    orderedAt: new Date(Date.UTC(2026, 0, 1, 0, index)).toISOString(),
    note: "n".repeat(10000),
    cost: 100
  }));
  const state = normalizeState(raw);
  const orders = getPupilById(state, pupilId).customOrders;
  assert.deepEqual(orders.map((order) => order.id), Array.from({ length: 20 }, (_, index) => `order-${4980 + index}`));
  assert.ok(orders.every((order) => order.note.length === 500));
  assert.ok(JSON.stringify(state).length < 4 * 1024 * 1024, "the state fits the server's 4 MB limit");
});

test("a new custom order keeps the same bounds", () => {
  // No custom item ships in today's catalogue; the order flow stays for saved items.
  const item = { id: "test-bespoke", name: "Test order", type: "bespoke", minLevel: 1, price: 1, description: "" };
  SHOP_ITEMS.push(item);
  try {
    let state = createInitialState();
    const pupilId = getCurrentClass(state).pupils[0].id;
    state = awardMoney(state, [pupilId], 100);
    for (let index = 0; index < 25; index += 1) {
      state = purchaseItem(state, pupilId, item.id, `order ${index} ${"w".repeat(10000)}`);
    }
    const orders = getPupilById(state, pupilId).customOrders;
    assert.equal(orders.length, 20);
    assert.ok(orders[0].note.startsWith("order 5 "));
    assert.ok(orders.at(-1).note.startsWith("order 24 "));
    assert.ok(orders.every((order) => order.note.length <= 500));
    assert.ok(state.events.every((event) => event.reason.length <= 520));
    assert.equal(getPupilById(state, pupilId).money, 75, "every order is still paid");
  } finally {
    SHOP_ITEMS.splice(SHOP_ITEMS.indexOf(item), 1);
  }
});

test("hearts stay whole: the fractional part of a change is dropped, as for XP and coins", () => {
  const state = createInitialState();
  const ids = getCurrentClass(state).pupils.map((pupil) => pupil.id);
  const hit = changeHpMany(state, ids, -1.5);
  assert.ok(ids.every((id) => getPupilById(hit, id).hp === 4));
  assert.equal(hit.events[0].amount, -1);
  assert.equal(getPupilById(changeHp(state, ids[0], -2.9), ids[0]).hp, 3);
  assert.equal(getPupilById(changeHp(changeHp(state, ids[0], -3), ids[0], 1.7), ids[0]).hp, 3);
  assert.equal(changeHpMany(state, ids, -0.4), state, "less than one heart changes nothing");
  assert.equal(changeHp(state, ids[0], 0.9), state);
});
