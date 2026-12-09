import assert from "node:assert/strict";
import { register } from "node:module";
import test from "node:test";
import { addPupil, createInitialState } from "../src/domain.mjs";
import { DEFAULT_LOOK, pupilLook, visiblePart } from "../src/items-3d-model.mjs";

// The runtimes load the bundled WebGL engine by URL; swap it for a fake one so
// their bookkeeping runs unchanged under Node.
const fakeEngine = "data:text/javascript," + encodeURIComponent(
  "export const createHeroViewer = (...args) => globalThis.__createHeroViewer(...args);"
);
register("data:text/javascript," + encodeURIComponent(`
export async function resolve(specifier, context, next) {
  if (specifier.includes("/assets/odyssey/viewer.js")) return { url: ${JSON.stringify(fakeEngine)}, shortCircuit: true };
  return next(specifier, context);
}`));

function element() {
  const classes = new Set();
  return {
    hidden: false, isConnected: true, parentElement: null, children: [], dataset: {}, style: {}, parts: {},
    classList: { add: name => classes.add(name), remove: name => classes.delete(name), contains: name => classes.has(name) },
    setAttribute() {}, removeAttribute() {},
    append(child) { child.parentElement = this; this.children.push(child); },
    querySelector(selector) { return this.parts[selector] || null; }
  };
}
globalThis.document = { createElement: element, body: element() };
globalThis.requestAnimationFrame = callback => setTimeout(callback, 0);

const appliedLooks = [];
let snapshots = 0;
globalThis.__createHeroViewer = async () => ({
  element: element(),
  applyState: look => { appliedLooks.push(look); },
  setAngle() {}, setRotation() {}, setVisible() {}, setTheme() {}, resize() {},
  snapshot: () => `data:image/webp;base64,shot-${++snapshots}`,
  destroy() {}
});
const settle = () => new Promise(resolve => setTimeout(resolve, 10));

test("a portrait evicted from the 160-entry cache no longer counts as ready", async () => {
  const { preloadHeroPortraits, heroPortraitsReady, cachedHeroPortrait } = await import("../src/portrait-runtime.mjs");
  const looks = Array.from({ length: 161 }, (_, index) => ({ ...DEFAULT_LOOK, hat: `look-${index}` }));
  await preloadHeroPortraits(looks);
  assert.equal(heroPortraitsReady(looks.slice(1)), true);
  assert.equal(heroPortraitsReady([looks[0]]), false, "the class bar would reach 100 % on a fallback card");
  assert.equal(cachedHeroPortrait(looks[0]), undefined);

  const rendered = snapshots;
  let progress;
  await preloadHeroPortraits([looks[0]], (done, total) => { progress = `${done}/${total}`; });
  assert.equal(snapshots, rendered + 1, "the evicted look is rendered again");
  assert.equal(progress, "1/1");
  assert.equal(heroPortraitsReady([looks[0]]), true);
  assert.ok(cachedHeroPortrait(looks[0]));
});

test("a viewer retried without a readable look still shows a dressed hero", async () => {
  const { mountOdysseyViewer, retryOdysseyViewer, unmountOdysseyViewer } = await import("../src/odyssey-runtime.mjs");
  const host = element();
  host.parts = { "[data-load-bar]": element(), ".viewer-recovery": element(), ".viewer-fallback": element() };
  try {
    host.dataset.look = "{not json";
    mountOdysseyViewer(host, {});
    await settle();
    retryOdysseyViewer();
    await settle();
    const look = appliedLooks.at(-1);
    assert.deepEqual(look, DEFAULT_LOOK);
    assert.equal(visiblePart({ shop_slot: "persona", shop_id: look.persona, part: "body" }, look), true);
    assert.equal(visiblePart({ shop_slot: "persona", shop_id: "male", part: "body" }, {}), false, "an empty look hides the body");
    assert.equal(host.classList.contains("is-loading"), false);

    const pupil = { ...DEFAULT_LOOK, persona: "female", hat: "wizard-hat" };
    mountOdysseyViewer(host, pupil);
    await settle();
    assert.deepEqual(appliedLooks.at(-1), pupil, "a complete look is applied unchanged");
  } finally {
    unmountOdysseyViewer();
  }
});

test("a pupil without a stored skin tone gets the domain's default tone in 3D", () => {
  const initial = createInitialState();
  const state = addPupil(initial, initial.classes[0].id, { name: "Tone", gender: "girl" });
  const pupil = state.classes[0].pupils.at(-1);
  const { skinTone, ...withoutTone } = pupil;
  assert.equal(pupilLook(withoutTone).tone, skinTone);
  assert.equal(pupilLook({ ...withoutTone, skinTone: "dark" }).tone, "dark");
});
