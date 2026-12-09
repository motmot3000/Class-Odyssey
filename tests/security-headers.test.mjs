import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { createGameServer } from "../server/server.mjs";
import { getLang, initLanguage } from "../src/i18n.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const GOOGLE_TAG = "https://www.googletagmanager.com";

async function serve(publicDir = ROOT) {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-csp-"));
  const server = createGameServer({ dataDir, publicDir, founderUsername: "founder.test", founderPassword: "founder-secret" });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const base = `http://127.0.0.1:${server.address().port}`;
  return {
    async policy(route, init) {
      const response = await fetch(base + route, init);
      await response.arrayBuffer();
      assert.equal(response.status, 200, route);
      return directives(response.headers.get("content-security-policy") || "");
    },
    async close() {
      server.closeAllConnections?.();
      await new Promise((resolve) => server.close(resolve));
      fs.rmSync(dataDir, { recursive: true, force: true });
    }
  };
}

function directives(policy) {
  return new Map(policy.split(";").map((part) => part.trim().split(/\s+/)).filter(([name]) => name).map(([name, ...sources]) => [name, sources]));
}

const sha256 = (source) => `'sha256-${crypto.createHash("sha256").update(source).digest("base64")}'`;

// Every HTML page the static handler serves: the root entry pages plus the
// workshops under assets/ and src/.
function servedPages() {
  const walk = (directory) => fs.readdirSync(path.join(ROOT, directory), { withFileTypes: true }).flatMap((entry) => {
    if (entry.name.startsWith(".")) return [];
    const relative = path.posix.join(directory, entry.name);
    if (entry.isDirectory()) return walk(relative);
    return entry.name.endsWith(".html") ? [relative] : [];
  });
  return ["index.html", "items-3d.html", "character-lab.html", "character-detail-study.html", "gamification.html", "gamification-en.html", "gamifier-sa-classe.html", "ludification-jeux-en-classe.html", "gamification-cours-anglais.html", ...walk("assets"), ...walk("src")];
}

test("every served HTML page gets a strict policy that still runs its own inline scripts", async () => {
  const app = await serve();
  try {
    for (const page of servedPages()) {
      const html = fs.readFileSync(path.join(ROOT, page), "utf8");
      const policy = await app.policy(page === "index.html" ? "/" : `/${page}`);
      assert.deepEqual(policy.get("default-src"), ["'self'"], page);
      assert.deepEqual(policy.get("object-src"), ["'none'"], page);
      assert.deepEqual(policy.get("base-uri"), ["'none'"], page);
      assert.deepEqual(policy.get("form-action"), ["'self'"], page);
      assert.deepEqual(policy.get("frame-ancestors"), ["'self'"], page);
      const scripts = policy.get("script-src");
      assert.ok(scripts?.includes("'self'"), page);
      // No keyword or scheme that would let injected markup run code.
      // 'wasm-unsafe-eval' compiles WebAssembly only, for the catalogue decoder,
      // and only on the pages that show the hero.
      for (const source of scripts) assert.match(source, /^('self'|'wasm-unsafe-eval'|'sha256-[A-Za-z0-9+/]+=*'|https:\/\/www\.googletagmanager\.com)$/, `${page}: ${source}`);
      assert.equal(scripts.includes("'wasm-unsafe-eval'"), ["index.html", "items-3d.html"].includes(page), page);
      // Each classic inline script is allowed, and only inline scripts of this page are.
      const classic = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(([, source]) => sha256(source));
      const inline = [...html.matchAll(/<script\b(?![^>]*\ssrc\s*=)[^>]*>([\s\S]*?)<\/script>/g)].map(([, source]) => sha256(source));
      for (const hash of classic) assert.ok(scripts.includes(hash), `${page}: inline script ${hash} is blocked`);
      for (const hash of scripts.filter((source) => source.startsWith("'sha256-"))) assert.ok(inline.includes(hash), `${page}: ${hash} is not one of its scripts`);
      // A policy with hashes still blocks inline handlers and javascript: URLs.
      assert.doesNotMatch(html, /<[a-z][^>]*\son[a-z]+\s*=/i, `${page}: inline event handler`);
      assert.doesNotMatch(html, /\b(?:href|src|action)\s*=\s*["']?\s*javascript:/i, `${page}: javascript: URL`);
    }
  } finally { await app.close(); }
});

test("Google Analytics is allowed only on the pages that load the consent manager", async () => {
  const app = await serve();
  try {
    for (const page of servedPages()) {
      const policy = await app.policy(page === "index.html" ? "/" : `/${page}`);
      const consent = fs.readFileSync(path.join(ROOT, page), "utf8").includes("tarteaucitron");
      assert.equal(policy.get("script-src").includes(GOOGLE_TAG), consent, page);
      if (!consent) continue;
      assert.ok(policy.get("img-src").includes("https://*.google-analytics.com"), page);
      for (const source of [GOOGLE_TAG, "https://*.google-analytics.com", "https://*.google.com"]) assert.ok(policy.get("connect-src").includes(source), `${page}: ${source}`);
    }
    // The 3D runtime reads the catalogue textures from blob: URLs.
    const home = await app.policy("/", { method: "HEAD" });
    assert.ok(home.get("connect-src").includes("blob:"));
    assert.ok(home.get("img-src").includes("blob:"));
  } finally { await app.close(); }
});

test("an inline script is allowed by the hash a browser computes, and follows edits", async () => {
  const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-csp-public-"));
  const page = path.join(publicDir, "assets", "demo", "index.html");
  fs.mkdirSync(path.dirname(page), { recursive: true });
  fs.writeFileSync(page, [
    "<!doctype html>",
    "<script>doSubmit()</script>",
    '<script type="application/ld+json">{"@context":"https://schema.org"}</script>',
    '<script src="./app.js"></script>'
  ].join("\n"));
  fs.mkdirSync(path.join(publicDir, "assets", "crlf"));
  fs.writeFileSync(path.join(publicDir, "assets", "crlf", "index.html"), "<script>\r\nconst inline = 1;\r\n</script>");
  const app = await serve(publicDir);
  try {
    // The example digest of the W3C CSP3 specification for `doSubmit()`; the
    // JSON-LD data block and the external script need no hash.
    assert.deepEqual((await app.policy("/assets/demo/")).get("script-src"), ["'self'", "'sha256-jzgBGA4UWFFmpOBq0JpdsySukE1FrEN5bUpoK8Z29fY='"]);
    // The HTML parser turns CRLF into LF before the browser hashes the text.
    assert.deepEqual((await app.policy("/assets/crlf/")).get("script-src"), ["'self'", sha256("\nconst inline = 1;\n")]);
    fs.writeFileSync(page, "<!doctype html>\n<script>document.title = 'edited';</script>");
    assert.deepEqual((await app.policy("/assets/demo/")).get("script-src"), ["'self'", sha256("document.title = 'edited';")]);
  } finally {
    await app.close();
    fs.rmSync(publicDir, { recursive: true, force: true });
  }
});

/* The banner script runs before the app module, so it repeats the choice of
 * initLanguage(); both must land on the same language in every situation. */
test("the cookie banner opens in the language the app picks", (t) => {
  const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
  const bannerScript = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(([, source]) => source).find((source) => source.includes("tarteaucitronForceLanguage"));
  assert.ok(bannerScript, "index.html must set tarteaucitronForceLanguage");
  const originals = new Map(["navigator", "localStorage", "document"].map((name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)]));
  t.after(() => {
    for (const [name, descriptor] of originals) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  });
  const browser = (stored, language, blocked) => {
    const items = new Map(stored ? [["classquest.lang", stored]] : []);
    const guard = () => { if (blocked) throw new Error("SecurityError: storage is disabled"); };
    return {
      navigator: { language },
      localStorage: {
        getItem: (key) => { guard(); return items.get(key) ?? null; },
        setItem: (key, value) => { guard(); items.set(key, String(value)); }
      },
      document: { documentElement: { lang: "fr" }, getElementById: () => null }
    };
  };
  const banner = (stored, language, blocked = false) => {
    const context = browser(stored, language, blocked);
    context.window = context;
    vm.runInNewContext(bannerScript, context);
    return context.tarteaucitronForceLanguage;
  };
  const app = (stored, language, blocked = false) => {
    for (const [name, value] of Object.entries(browser(stored, language, blocked))) {
      Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
    }
    initLanguage();
    return getLang();
  };
  // French is the default, whatever the browser announces (Googlebot is en-US):
  // only an English choice kept in storage opens the app, and the banner, in English.
  assert.equal(banner(null, "en-US"), "fr");
  assert.equal(banner(null, "fr-CH"), "fr");
  assert.equal(banner("fr", "en-US"), "fr");
  assert.equal(banner("en", "fr-CH"), "en");
  assert.equal(app(null, "en-US"), "fr");
  assert.equal(app(null, "", true), "fr", "no language and blocked storage still gives French");
  assert.equal(app("en", "fr-CH"), "en");
  for (const stored of [null, "fr", "en"]) {
    for (const language of ["", "fr", "fr-CH", "FR-ca", "en-US", "en", "de-DE"]) {
      for (const blocked of [false, true]) {
        assert.equal(banner(stored, language, blocked), app(stored, language, blocked), JSON.stringify({ stored, language, blocked }));
      }
    }
  }
});
