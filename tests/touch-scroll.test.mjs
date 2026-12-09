import test from "node:test";
import assert from "node:assert/strict";
import { enableDragScroll } from "../src/touch-scroll.mjs";

class FakeElement {
  constructor(tag, attrs = {}, parent = null) {
    Object.assign(this, { tag, attrs, parentElement: parent, scrollTop: 0, scrollLeft: 0, scrollHeight: 0, clientHeight: 0, scrollWidth: 0, clientWidth: 0 });
    this.classList = { add() {}, remove() {} };
  }
  matches(selector) {
    return selector.split(",").map((part) => part.trim()).some((part) => {
      const attribute = part.match(/^\[([\w-]+)(?:='([^']*)')?\]$/);
      if (attribute) return attribute[1] in this.attrs && (attribute[2] === undefined || this.attrs[attribute[1]] === attribute[2]);
      return part === this.tag;
    });
  }
  closest(selector) {
    for (let node = this; node; node = node.parentElement) if (node.matches(selector)) return node;
    return null;
  }
  setPointerCapture() {}
  releasePointerCapture() {}
}

function board() {
  const root = new FakeElement("html");
  Object.assign(root, { scrollHeight: 3000, clientHeight: 800 });
  const body = new FakeElement("body", {}, root);
  const grid = new FakeElement("div", {}, body);
  const card = new FakeElement("button", { "data-drag-scroll": "" }, grid);
  const button = new FakeElement("button", {}, grid);
  const listeners = {};
  const doc = {
    scrollingElement: root,
    documentElement: root,
    body,
    addEventListener: (type, listener) => { listeners[type] = listener; },
    removeEventListener: () => {}
  };
  const win = {
    Element: FakeElement,
    getComputedStyle: () => ({ overflowX: "visible", overflowY: "visible" }),
    getSelection: () => "",
    addEventListener: () => {},
    removeEventListener: () => {}
  };
  enableDragScroll(doc, win);
  const fire = (type, target, y) => {
    const event = {
      type, target, button: 0, pointerId: 1, pointerType: "mouse", clientX: 100, clientY: y,
      defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; },
      stopPropagation() {}
    };
    listeners[type](event);
    return event;
  };
  return { root, card, button, fire };
}

test("a press that moves on a card button pans the board and swallows the click", () => {
  const { root, card, fire } = board();
  fire("pointerdown", card, 500);
  fire("pointermove", card, 450);
  fire("pointermove", card, 380);
  fire("pointerup", card, 380);
  assert.equal(root.scrollTop, 120);
  assert.equal(fire("click", card, 380).defaultPrevented, true);
});

test("a still press on a card button stays a click", () => {
  const { root, card, fire } = board();
  fire("pointerdown", card, 500);
  fire("pointerup", card, 500);
  assert.equal(root.scrollTop, 0);
  assert.equal(fire("click", card, 500).defaultPrevented, false);
});

test("ordinary buttons still never start a pan", () => {
  const { root, button, fire } = board();
  fire("pointerdown", button, 500);
  fire("pointermove", button, 300);
  fire("pointerup", button, 300);
  assert.equal(root.scrollTop, 0);
});
