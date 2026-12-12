import assert from "node:assert/strict";
import test from "node:test";
import { SUPPORT, supportUrl, methodAvailable } from "../src/support-links.mjs";
import { renderAppFooter } from "../src/views/footer.mjs";
import { renderCoffeeDialog } from "../src/views/beta.mjs";
import { setLang } from "../src/i18n.mjs";

const LIVE_CARD_5_CHF = "https://buy.stripe.com/fZu3cvc3H7t670u9K91Fe01";

test("the coffee support offers one live 5 CHF card payment link", () => {
  assert.deepEqual(SUPPORT.amounts.map((tier) => tier.id), ["breakfast"]);
  assert.equal(SUPPORT.amounts[0].amount, 5);
  assert.equal(SUPPORT.defaultAmount, "breakfast");
  assert.equal(supportUrl("card", "breakfast"), LIVE_CARD_5_CHF);
  assert.equal(supportUrl("card", "coffee"), "");
  assert.equal(supportUrl("card", "lunch"), "");
  assert.equal(methodAvailable(SUPPORT.methods.find((method) => method.id === "card")), true);
  assert.equal(methodAvailable(SUPPORT.methods.find((method) => method.id === "twint")), false);
  assert.doesNotMatch(JSON.stringify(SUPPORT), /test_/);
});

test("the footer offers the coffee link to visitors and the bug report once signed in", () => {
  setLang("fr");
  try {
    const visitor = renderAppFooter({ signedIn: false });
    assert.match(visitor, /data-action="open-coffee"/);
    assert.match(visitor, /Offrir un café/);
    assert.doesNotMatch(visitor, /data-action="open-bug-report"/);

    const member = renderAppFooter({ signedIn: true });
    assert.match(member, /data-action="open-coffee"/);
    assert.match(member, /data-action="open-bug-report"/);
    assert.match(member, /Signaler un bug/);
  } finally {
    setLang("en");
  }
});

test("the coffee dialog shows the single 5 CHF choice", () => {
  setLang("fr");
  try {
    const html = renderCoffeeDialog();
    assert.equal((html.match(/name="coffee-amount"/g) || []).length, 1);
    assert.match(html, /5 CHF/);
    assert.match(html, /data-method="card"/);
  } finally {
    setLang("en");
  }
});
