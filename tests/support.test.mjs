import assert from "node:assert/strict";
import test from "node:test";
import fs from "node:fs";
import { SUPPORT, supportUrl, methodAvailable } from "../src/support-links.mjs";
import { renderAppFooter } from "../src/views/footer.mjs";
import { renderCoffeeDialog, renderBetaNotice } from "../src/views/beta.mjs";
import { renderWelcome } from "../src/views/welcome.mjs";
import { renderRules } from "../src/views/rules.mjs";
import { renderConsent } from "../src/views/consent.mjs";
import { renderAdmin } from "../src/views/admin.mjs";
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

test("the coffee dialog has a single Valider button and no amount or method chooser", () => {
  setLang("fr");
  try {
    const html = renderCoffeeDialog();
    assert.equal((html.match(/name="coffee-amount"/g) || []).length, 0);
    assert.doesNotMatch(html, /type="radio"/);
    assert.doesNotMatch(html, /twint|paypal|Bientôt/i);
    const payButtons = html.match(/<button[^>]*data-action="coffee-pay"[^>]*>[^<]*<\/button>/g) || [];
    assert.equal(payButtons.length, 1);
    assert.match(payButtons[0], /data-method="card"/);
    assert.match(payButtons[0], />Valider</);
    setLang("en");
    assert.match(renderCoffeeDialog(), /data-method="card"[^>]*>Confirm</);
  } finally {
    setLang("en");
  }
});

test("the dev notice appears on the sign-in view only, with the coffee button and no bug report", () => {
  setLang("fr");
  try {
    const welcome = renderWelcome();
    assert.match(welcome, /class="welcome-notice"/);
    assert.match(welcome, /C'est en dev early, merci pour votre compréhension : pour soutenir, buy me a coffee ou signaler un bug\./);
    assert.equal((welcome.match(/data-action="open-coffee"/g) || []).length, 1);
    assert.match(welcome, /Offrir un café/);
    assert.doesNotMatch(welcome, /data-action="open-bug-report"/);
    assert.match(renderWelcome({ tab: "signup" }), /class="welcome-notice"/);

    setLang("en");
    assert.match(renderWelcome(), /It's in early dev, thank you for your understanding: to support it, buy me a coffee or report a bug\./);

    for (const other of [renderBetaNotice(), renderRules({ unlocked: true }), renderConsent(), renderAdmin(), renderAppFooter({ signedIn: false })]) {
      assert.doesNotMatch(other, /welcome-notice/);
    }
  } finally {
    setLang("en");
  }
});

test("the footer signs the app as developed by Le Cagibi, with a safe link and a local logo", () => {
  setLang("fr");
  try {
    for (const signedIn of [false, true]) {
      const html = renderAppFooter({ signedIn });
      const link = html.match(/<a [^>]*href="https:\/\/lecagibi\.ch"[^>]*>/)?.[0] || "";
      assert.ok(link, "signature link to lecagibi.ch");
      assert.match(link, /target="_blank"/);
      assert.match(link, /rel="noopener noreferrer"/);
      assert.match(html, /Développé par/);
      assert.match(html, /<img src="\.\/assets\/lecagibi-logo\.png" alt="Le Cagibi"/);
      assert.doesNotMatch(html.slice(html.indexOf("app-footer-made")), /thomaswunsche/i);
    }
    setLang("en");
    assert.match(renderAppFooter(), /Developed by/);
  } finally {
    setLang("en");
  }
});

test("the signature logo ships with the repository as a PNG", () => {
  const file = new URL("../assets/lecagibi-logo.png", import.meta.url);
  assert.equal(fs.readFileSync(file).subarray(1, 4).toString("latin1"), "PNG");
});
