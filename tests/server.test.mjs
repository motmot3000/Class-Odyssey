import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import zlib from "node:zlib";
import { createGameServer, startServer } from "../server/server.mjs";
import { createApi } from "../server/api.mjs";
import { TERMS_VERSION } from "../src/terms.mjs";

const FOUNDER = { username: "founder.test", password: "founder-secret" };

for (const { name, autoPort, dynamicPort } of [
  { name: "startup reports the actual OS-assigned port", autoPort: false, dynamicPort: true },
  { name: "development startup recovers from an occupied port", autoPort: true, dynamicPort: false },
  { name: "normal startup preserves the configured port on a conflict", autoPort: false, dynamicPort: false }
]) {
  test(name, { timeout: 5000 }, async (t) => {
    const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-startup-"));
    const blocker = net.createServer();
    let server;
    t.after(async () => {
      if (server) await new Promise((resolve) => server.close(resolve));
      await new Promise((resolve) => blocker.close(resolve));
      fs.rmSync(dataDir, { recursive: true, force: true });
    });
    const log = t.mock.method(console, "log", () => {});
    const warn = t.mock.method(console, "warn", () => {});
    await new Promise((resolve, reject) => {
      blocker.once("error", reject);
      blocker.listen(0, "127.0.0.1", resolve);
    });
    const occupiedPort = blocker.address().port;
    server = startServer({
      dataDir,
      founderUsername: FOUNDER.username,
      founderPassword: FOUNDER.password,
      host: "127.0.0.1",
      port: dynamicPort ? 0 : occupiedPort,
      autoPort
    });
    if (!autoPort && !dynamicPort) {
      const error = await new Promise((resolve) => server.once("error", resolve));
      assert.equal(error.code, "EADDRINUSE");
      assert.equal(server.listening, false);
      assert.equal(log.mock.callCount(), 0);
      assert.equal(warn.mock.callCount(), 0);
      return;
    }
    await new Promise((resolve) => server.once("listening", resolve));
    const port = server.address().port;
    assert.ok(port > 0);
    assert.notEqual(port, occupiedPort);
    assert.deepEqual(log.mock.calls.map((call) => call.arguments), [
      [`Class Odyssey backend on http://127.0.0.1:${port}`]
    ]);
    assert.equal(warn.mock.callCount(), autoPort ? 1 : 0);
    const response = await fetch(`http://127.0.0.1:${port}/api/health`);
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { ok: true });
  });
}

async function fixture({ legacyState, rateLimit, signinBurst, publicDir, mailer, consoleKey } = {}) {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-"));
  if (legacyState) fs.writeFileSync(path.join(dataDir, "state.json"), JSON.stringify(legacyState));
  const server = createGameServer({
    dataDir,
    founderUsername: FOUNDER.username,
    founderPassword: FOUNDER.password,
    rateLimit,
    signinBurst,
    publicDir,
    mailer,
    consoleKey
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  const base = `http://127.0.0.1:${address.port}`;

  // Like a browser, send each session's HttpOnly bind cookie back with its token.
  const binds = new Map();
  const cookieFor = (token) => binds.get(token) || "";

  async function request(route, { method = "GET", token, body, rawBody } = {}) {
    const headers = {};
    if (token) {
      headers["X-Session-Token"] = token;
      if (binds.has(token)) headers.Cookie = binds.get(token);
    }
    if (body !== undefined || rawBody !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch(`${base}${route}`, {
      method,
      headers,
      body: rawBody !== undefined ? rawBody : body === undefined ? undefined : JSON.stringify(body)
    });
    const payload = await response.json().catch(() => null);
    const bind = response.headers.getSetCookie().find((cookie) => cookie.startsWith("classodyssey_bind="));
    if (bind && payload?.token) binds.set(payload.token, bind.split(";")[0]);
    return { response, payload };
  }

  async function close() {
    // A streamed static response leaves its socket in keep-alive: close() alone
    // would wait for the timeout, which used to set the pace of the whole suite.
    server.closeAllConnections?.();
    await new Promise((resolve) => server.close(resolve));
    fs.rmSync(dataDir, { recursive: true, force: true });
  }
  return { dataDir, request, cookieFor, close, base, server };
}

async function signIn(request, username = FOUNDER.username, password = FOUNDER.password) {
  const result = await request("/api/session", { method: "POST", body: { username, password } });
  assert.equal(result.response.status, 200);
  return result.payload;
}

test("merged workshop entry points are served without exposing private files", async () => {
  const app = await fixture();
  try {
    for (const route of ["/items-3d.html", "/character-lab.html", "/character-detail-study.html", "/gamification.html", "/assets/labs/index.html", "/assets/characters-refined/index.html"]) {
      const { response } = await app.request(route);
      assert.equal(response.status, 200, route);
      assert.match(response.headers.get("content-type"), /text\/html/);
    }
    for (const route of ["/.git", "/.env", "/.env.missing", "/server/server.mjs", "/server/missing.mjs", "/package.json", "/prototype/odyssey/index.html", "/styles.css"]) {
      assert.equal((await app.request(route)).response.status, 404, route);
    }
  } finally { await app.close(); }
});

test("robots.txt and sitemap.xml are served for classodyssey.com and internal pages are noindex", async () => {
  const app = await fixture();
  try {
    const robots = await fetch(app.base + "/robots.txt");
    assert.equal(robots.status, 200);
    assert.match(robots.headers.get("content-type"), /text\/plain/);
    const robotsBody = await robots.text();
    assert.match(robotsBody, /User-agent: \*/);
    assert.match(robotsBody, /Disallow: \/api\//);
    assert.match(robotsBody, /Sitemap: https:\/\/classodyssey\.com\/sitemap\.xml/);

    const sitemap = await fetch(app.base + "/sitemap.xml");
    assert.equal(sitemap.status, 200);
    assert.match(sitemap.headers.get("content-type"), /application\/xml/);
    const sitemapBody = await sitemap.text();
    assert.match(sitemapBody, /<loc>https:\/\/classodyssey\.com\/<\/loc>/);
    assert.match(sitemapBody, /<lastmod>\d{4}-\d{2}-\d{2}<\/lastmod>/);

    const workshop = await fetch(app.base + "/character-lab.html");
    assert.equal(workshop.headers.get("x-robots-tag"), "noindex");

    // The teaching dossier is public and indexable, with its canonical URL.
    const dossier = await fetch(app.base + "/gamification.html");
    assert.equal(dossier.status, 200);
    assert.equal(dossier.headers.get("x-robots-tag"), null);
    assert.equal(dossier.headers.get("link"), '<https://classodyssey.com/gamification.html>; rel="canonical"');
    const dossierEn = await fetch(app.base + "/gamification-en.html");
    assert.equal(dossierEn.status, 200);
    assert.equal(dossierEn.headers.get("x-robots-tag"), null);
    assert.equal(dossierEn.headers.get("link"), '<https://classodyssey.com/gamification-en.html>; rel="canonical"');
    assert.match(sitemapBody, /gamification-en\.html/);
    assert.match(sitemapBody, /hreflang="en"/);
    assert.match(sitemapBody, /hreflang="x-default"/);

    const home = await fetch(app.base + "/");
    assert.equal(home.headers.get("x-robots-tag"), null);
    assert.equal(home.headers.get("link"), '<https://classodyssey.com/>; rel="canonical"');

    // The relay host keeps the dossier reachable but out of the index.
    const relayDossier = await new Promise((resolve, reject) => {
      http.get({ host: "127.0.0.1", port: Number(new URL(app.base).port), path: "/gamification.html", headers: { Host: "www.thomaswunsche.com" } }, (response) => {
        response.resume();
        response.on("end", () => resolve(response));
      }).on("error", reject);
    });
    assert.equal(relayDossier.headers["x-robots-tag"], "noindex");

    const canonical = await fetch(app.base + "/index.html", { redirect: "manual" });
    assert.equal(canonical.status, 301);
    assert.equal(canonical.headers.get("location"), "./");
    // Behind the relay the browser asked for /classodyssey/index.html.
    assert.equal(new URL("./", "https://www.thomaswunsche.com/classodyssey/index.html").href, "https://www.thomaswunsche.com/classodyssey/");

    // The personal relay host keeps working but never enters the index.
    const relay = await new Promise((resolve, reject) => {
      http.get({ host: "127.0.0.1", port: Number(new URL(app.base).port), path: "/", headers: { Host: "www.thomaswunsche.com" } }, (response) => {
        response.resume();
        response.on("end", () => resolve(response));
      }).on("error", reject);
    });
    assert.equal(relay.headers["x-robots-tag"], "noindex");
  } finally { await app.close(); }
});

test("self-hosted consent assets are served with their real content types", async () => {
  const app = await fixture();
  try {
    for (const route of [
      "/assets/consent/tarteaucitron/tarteaucitron.js",
      "/assets/consent/tarteaucitron/tarteaucitron.services.js",
      "/assets/consent/tarteaucitron-init.js",
      "/assets/consent/cookies.css",
      "/assets/consent/tarteaucitron/lang/tarteaucitron.fr.min.js",
      "/assets/consent/tarteaucitron/lang/tarteaucitron.en.min.js"
    ]) {
      const response = await fetch(app.base + route);
      assert.equal(response.status, 200, route);
    }
    assert.match((await fetch(app.base + "/assets/consent/tarteaucitron/tarteaucitron.js")).headers.get("content-type"), /javascript/);
    assert.match((await fetch(app.base + "/assets/consent/cookies.css")).headers.get("content-type"), /text\/css/);
  } finally { await app.close(); }
});

test("oversized request bodies produce a usable 413 response", async () => {
  const app = await fixture();
  try {
    const result = await app.request("/api/session", { method: "POST", rawBody: JSON.stringify({ username: "x".repeat(6000) }) });
    assert.equal(result.response.status, 413);
    assert.equal(result.payload.error, "payload too large");
    assert.equal((await app.request("/api/health")).response.status, 200);
  } finally { await app.close(); }
});

test("static serving handles indexes and rejects missing assets, dotfiles and private symlinks", async () => {
  const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-public-"));
  fs.mkdirSync(path.join(publicDir, "assets", "demo"), { recursive: true });
  fs.writeFileSync(path.join(publicDir, "index.html"), "<h1>App</h1>");
  fs.writeFileSync(path.join(publicDir, "assets", "demo", "index.html"), "<h1>Workshop</h1>");
  fs.writeFileSync(path.join(publicDir, "assets", ".env"), "private-test-marker");
  const app = await fixture({ publicDir });
  try {
    fs.symlinkSync(path.join(app.dataDir, "accounts.json"), path.join(publicDir, "assets", "leak.json"));
    for (const route of ["/src/missing.mjs", "/assets/missing.glb", "/assets/.env", "/assets/leak.json"]) {
      assert.equal((await app.request(route)).response.status, 404, route);
    }
    const response = await fetch(app.base + "/assets/demo/");
    assert.equal(await response.text(), "<h1>Workshop</h1>");
    assert.equal(response.headers.get("x-content-type-options"), "nosniff");
    const head = await fetch(app.base + "/assets/demo/index.html", { method: "HEAD" });
    assert.equal(await head.text(), "");
    assert.equal(head.headers.get("content-length"), String(Buffer.byteLength("<h1>Workshop</h1>")));
    assert.equal(head.headers.get("x-robots-tag"), "noindex");
  } finally { await app.close(); fs.rmSync(publicDir, { recursive: true, force: true }); }
});

test("a catalogue can be resumed with a single Range instead of restarting", async () => {
  const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-range-"));
  fs.mkdirSync(path.join(publicDir, "assets"), { recursive: true });
  fs.writeFileSync(path.join(publicDir, "assets", "model.glb"), Buffer.alloc(5000, 7));
  const app = await fixture({ publicDir });
  try {
    const route = "/assets/model.glb";
    const full = await fetch(app.base + route);
    assert.equal(full.headers.get("accept-ranges"), "bytes");
    await full.arrayBuffer();

    const partial = await fetch(app.base + route, { headers: { Range: "bytes=0-99" } });
    assert.equal(partial.status, 206);
    assert.equal(partial.headers.get("content-range"), "bytes 0-99/5000");
    assert.equal(partial.headers.get("content-length"), "100");
    assert.equal((await partial.arrayBuffer()).byteLength, 100);

    // A resume is only valid while the file is the same one.
    const resumed = await fetch(app.base + route, { headers: { Range: "bytes=0-9", "If-Range": full.headers.get("etag") } });
    assert.equal(resumed.status, 206);
    const stale = await fetch(app.base + route, { headers: { Range: "bytes=0-9", "If-Range": "\"stale-0-0\"" } });
    assert.equal(stale.status, 200);
    assert.equal((await stale.arrayBuffer()).byteLength, 5000);

    const beyond = await fetch(app.base + route, { headers: { Range: "bytes=9000-" } });
    assert.equal(beyond.status, 416);
    assert.equal(beyond.headers.get("content-range"), "bytes */5000");
  } finally { await app.close(); fs.rmSync(publicDir, { recursive: true, force: true }); }
});

test("a precompressed catalogue goes only to clients that accept it, and only while it decodes to the file", async () => {
  const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-encoded-"));
  fs.mkdirSync(path.join(publicDir, "assets"), { recursive: true });
  const model = path.join(publicDir, "assets", "model.glb");
  const content = Buffer.from(Array.from({ length: 20000 }, (_, index) => (index % 7 ? 65 : index % 251)));
  const brotli = zlib.brotliCompressSync(content);
  fs.writeFileSync(model, content);
  fs.writeFileSync(`${model}.br`, brotli);
  const app = await fixture({ publicDir });
  // Raw bytes: fetch would decode the body and cannot show a ranged Brotli body.
  const get = (headers = {}) => new Promise((resolve, reject) => {
    http.get(`${app.base}/assets/model.glb`, { headers }, (response) => {
      const chunks = [];
      response.on("data", (chunk) => chunks.push(chunk));
      response.on("end", () => resolve({ status: response.statusCode, headers: response.headers, body: Buffer.concat(chunks) }));
    }).on("error", reject);
  });
  const pause = () => new Promise((resolve) => setTimeout(resolve, 10));
  try {
    const plain = await get({ "Accept-Encoding": "gzip" });
    assert.equal(plain.headers["content-encoding"], undefined);
    assert.equal(plain.headers.vary, "Accept-Encoding");
    assert.deepEqual(plain.body, content);

    // The copy is checked against the file in the background, then served.
    let encoded = await get({ "Accept-Encoding": "gzip, br" });
    for (let attempt = 0; attempt < 200 && !encoded.headers["content-encoding"]; attempt++) {
      assert.deepEqual(encoded.body, content);
      await pause();
      encoded = await get({ "Accept-Encoding": "gzip, br" });
    }
    assert.equal(encoded.headers["content-encoding"], "br");
    assert.equal(encoded.headers["content-type"], "model/gltf-binary");
    assert.equal(encoded.headers["content-length"], String(brotli.length));
    assert.equal(encoded.headers.vary, "Accept-Encoding");
    assert.deepEqual(zlib.brotliDecompressSync(encoded.body), content);
    assert.notEqual(encoded.headers.etag, plain.headers.etag);

    // Each representation keeps its own validator and its own byte ranges.
    assert.equal((await get({ "Accept-Encoding": "br", "If-None-Match": encoded.headers.etag })).status, 304);
    assert.equal((await get({ "Accept-Encoding": "gzip", "If-None-Match": encoded.headers.etag })).status, 200);
    assert.equal((await get({ "Accept-Encoding": "gzip", "If-None-Match": plain.headers.etag })).status, 304);
    const partial = await get({ "Accept-Encoding": "br", Range: "bytes=0-9", "If-Range": encoded.headers.etag });
    assert.equal(partial.status, 206);
    assert.equal(partial.headers["content-encoding"], "br");
    assert.equal(partial.headers["content-range"], `bytes 0-9/${brotli.length}`);
    assert.deepEqual(partial.body, brotli.subarray(0, 10));
    assert.equal((await get({ "Accept-Encoding": "br;q=0, gzip" })).headers["content-encoding"], undefined);

    // A rebuilt model next to a stale copy ships its new bytes, never the old ones.
    const rebuilt = Buffer.concat([content, Buffer.from("rebuilt")]);
    fs.writeFileSync(model, rebuilt);
    for (let attempt = 0; attempt < 30; attempt++) {
      const response = await get({ "Accept-Encoding": "br" });
      assert.equal(response.headers["content-encoding"], undefined);
      assert.deepEqual(response.body, rebuilt);
      await pause();
    }
  } finally { await app.close(); fs.rmSync(publicDir, { recursive: true, force: true }); }
});

test("build inputs and sources under assets are never downloadable", async () => {
  const publicDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-assets-"));
  fs.mkdirSync(path.join(publicDir, "assets"), { recursive: true });
  for (const name of ["hero.blend", "hero.blend1", "render.py", "sheet.psd", "sky.exr", "hero.glb"]) {
    fs.writeFileSync(path.join(publicDir, "assets", name), "x");
  }
  const app = await fixture({ publicDir });
  try {
    // 364 MB of Blender sources used to be served next to the models they build.
    for (const name of ["hero.blend", "hero.blend1", "render.py", "sheet.psd", "sky.exr"]) {
      assert.equal((await app.request(`/assets/${name}`)).response.status, 404, name);
    }
    assert.equal((await app.request("/assets/hero.glb")).response.status, 200);
  } finally { await app.close(); fs.rmSync(publicDir, { recursive: true, force: true }); }
});

test("a token revoked while a state body arrives cannot perform a late write", async () => {
  const app = await fixture();
  let upload;
  try {
    const { token } = await signIn(app.request);
    const received = new Promise(resolve => app.server.once("request", resolve));
    const result = new Promise((resolve, reject) => {
      upload = http.request(app.base + "/api/state", { method: "PUT", headers: { "X-Session-Token": token, Cookie: app.cookieFor(token), "Content-Type": "application/json" } }, response => {
        response.resume();
        response.on("end", () => resolve(response.statusCode));
      });
      upload.on("error", reject);
    });
    upload.write('{"revision":0,"classes":');
    await received;
    await app.request("/api/session", { method: "DELETE", token });
    upload.end('[{"id":"7p","pupils":[{"id":"late","name":"Late write"}]}]}');
    assert.equal(await result, 401);
    const next = await signIn(app.request);
    const state = await app.request("/api/state", { token: next.token });
    assert.equal(state.payload.revision, 0);
    assert.equal(state.payload.classes.length, 0);
  } finally { upload?.destroy(); await app.close(); }
});

test("a session token works only alongside the HttpOnly cookie issued with it", async () => {
  const app = await fixture();
  try {
    const signin = await app.request("/api/session", { method: "POST", body: { username: FOUNDER.username, password: FOUNDER.password } });
    const cookie = signin.response.headers.getSetCookie().find((value) => value.startsWith("classodyssey_bind="));
    assert.match(cookie, /; Path=\/api; HttpOnly; SameSite=Strict; Max-Age=1209600$/);
    const { token } = signin.payload;
    const other = await signIn(app.request);
    const stateWith = (headers) => fetch(`${app.base}/api/state`, { headers: { "X-Session-Token": token, ...headers } });
    assert.equal((await stateWith({ Cookie: app.cookieFor(token) })).status, 200);
    assert.equal((await stateWith({})).status, 401);
    assert.equal((await stateWith({ Cookie: app.cookieFor(other.token) })).status, 401);
    const signout = await app.request("/api/session", { method: "DELETE", token });
    assert.match(signout.response.headers.getSetCookie().join("\n"), /^classodyssey_bind=; Path=\/api; HttpOnly; SameSite=Strict; Max-Age=0$/m);
  } finally { await app.close(); }
});

test("sessions opened before the bind cookie keep working until they expire", async () => {
  const app = await fixture();
  try {
    const { token } = await signIn(app.request);
    const file = path.join(app.dataDir, "sessions.json");
    const sessions = JSON.parse(fs.readFileSync(file, "utf8"));
    for (const session of Object.values(sessions)) delete session.bindHash;
    fs.writeFileSync(file, JSON.stringify(sessions));
    assert.equal((await fetch(`${app.base}/api/state`, { headers: { "X-Session-Token": token } })).status, 200);
  } finally { await app.close(); }
});

async function signUp(request, username, password = "teacher-secret") {
  const result = await request("/api/accounts", {
    method: "POST",
    body: { username, email: `${username}@example.test`, displayName: `Class ${username}`, password, termsAccepted: true }
  });
  assert.equal(result.response.status, 201);
  return result.payload;
}

test("first initialization requires environment-supplied founder credentials", () => {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-init-"));
  try {
    assert.throws(() => createGameServer({ dataDir }), /FOUNDER_USERNAME and FOUNDER_PASSWORD/);
    assert.equal(fs.existsSync(path.join(dataDir, "accounts.json")), false);
  } finally {
    fs.rmSync(dataDir, { recursive: true, force: true });
  }
});

test("legacy state is transactionally adopted by the admin founder and retained for recovery", async () => {
  const legacy = {
    activeClassId: "7p",
    classes: [{ id: "7p", name: "7P", pupils: [{ id: "legacy-pupil", name: "Legacy" }] }],
    events: []
  };
  const app = await fixture({ legacyState: legacy });
  try {
    assert.equal(fs.existsSync(path.join(app.dataDir, "state.json")), false);
    assert.equal(fs.existsSync(path.join(app.dataDir, "state.json.migrated")), true);
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(app.dataDir, "state.json.migrated"), "utf8")), legacy);

    const founder = await signIn(app.request);
    assert.equal(founder.account.role, "admin");
    const state = await app.request("/api/state", { token: founder.token });
    assert.equal(state.payload.classes[0].pupils[0].name, "Legacy");
    assert.equal(state.payload.revision, 0);

    const stored = fs.readFileSync(path.join(app.dataDir, "accounts.json"), "utf8");
    assert.doesNotMatch(stored, new RegExp(FOUNDER.password));
  } finally {
    await app.close();
  }
});

test("signup, sessions, empty state, isolation, backups and revision conflicts work over HTTP", async () => {
  const app = await fixture();
  try {
    const alpha = await signUp(app.request, "teacher.alpha");
    const beta = await signUp(app.request, "teacher.beta");
    assert.equal(alpha.account.role, "teacher");

    const empty = await app.request("/api/state", { token: alpha.token });
    assert.equal(empty.response.status, 200);
    assert.deepEqual(empty.payload.classes, []);
    assert.equal(empty.payload.revision, 0);
    assert.equal((await app.request("/api/state", { method: "PUT", token: alpha.token, rawBody: "[]" })).response.status, 400);
    assert.equal((await app.request("/api/state", { method: "PUT", token: alpha.token, body: { revision: 0, classes: [1] } })).response.status, 400);
    assert.equal((await app.request("/api/session/verify", { method: "POST", token: alpha.token, rawBody: "true" })).response.status, 400);

    const alphaState = {
      ...empty.payload,
      classes: [{ id: "7p", name: "7P", pupils: [{ id: "alpha-pupil", name: "Alpha pupil" }] }]
    };
    const saved = await app.request("/api/state", { method: "PUT", token: alpha.token, body: alphaState });
    assert.equal(saved.response.status, 200);
    assert.equal(saved.payload.revision, 1);

    const betaState = await app.request("/api/state", { token: beta.token });
    assert.equal(betaState.payload.classes.some((item) => item.pupils.length), false);

    const stale = await app.request("/api/state", { method: "PUT", token: alpha.token, body: alphaState });
    assert.equal(stale.response.status, 409);
    assert.deepEqual(stale.payload, { error: "state revision conflict", revision: 1 });
    const current = await app.request("/api/state", { token: alpha.token });
    assert.equal(current.payload.classes[0].pupils[0].name, "Alpha pupil");

    const backups = path.join(app.dataDir, "accounts", alpha.account.id, "backups");
    assert.ok(fs.readdirSync(backups).some((name) => name.startsWith("state-")));

    const signedOut = await app.request("/api/session", { method: "DELETE", token: beta.token });
    assert.equal(signedOut.response.status, 200);
    const rejected = await app.request("/api/state", { token: beta.token });
    assert.equal(rejected.response.status, 401);
  } finally {
    await app.close();
  }
});

test("account settings and email persist per account and stay changeable", async () => {
  const app = await fixture();
  try {
    const teacher = await signUp(app.request, "settings.teacher");
    assert.ok(teacher.account.email.startsWith("settings.teacher@") && teacher.account.email.includes("."));
    assert.deepEqual(teacher.account.settings, { language: null, theme: null, onboarding: { completed: false, step: 0 } });

    const updated = await app.request("/api/account/settings", {
      method: "PUT", token: teacher.token,
      body: { language: "fr", theme: "dark", onboarding: { step: 2 } }
    });
    assert.equal(updated.response.status, 200);
    assert.deepEqual(updated.payload.account.settings, { language: "fr", theme: "dark", onboarding: { completed: false, step: 2 } });

    // A partial patch keeps the keys it does not send.
    const completed = await app.request("/api/account/settings", {
      method: "PUT", token: teacher.token, body: { onboarding: { completed: true } }
    });
    assert.deepEqual(completed.payload.account.settings, { language: "fr", theme: "dark", onboarding: { completed: true, step: 2 } });

    // Invalid values are ignored rather than stored.
    const invalid = await app.request("/api/account/settings", {
      method: "PUT", token: teacher.token, body: { theme: "neon", language: "de" }
    });
    assert.equal(invalid.payload.account.settings.theme, "dark");
    assert.equal(invalid.payload.account.settings.language, "fr");

    // Settings are protected and signup requires a usable email address.
    assert.equal((await app.request("/api/account/settings", { method: "PUT", body: { theme: "dark" } })).response.status, 401);
    assert.equal((await app.request("/api/accounts", { method: "POST", body: { username: "noemail", password: "password" } })).response.status, 400);
    assert.equal((await app.request("/api/accounts", { method: "POST", body: { username: "bademail", email: "nope", password: "password" } })).response.status, 400);

    // The email is the account identity: it becomes the username, and the
    // display name defaults to its local part.
    const emailOnly = await app.request("/api/accounts", { method: "POST", body: { email: "marie.dupont@example.test", password: "password", termsAccepted: true } });
    assert.equal(emailOnly.response.status, 201);
    assert.equal(emailOnly.payload.account.username, emailOnly.payload.account.email);
    assert.equal(emailOnly.payload.account.displayName, "marie.dupont");
    assert.equal(emailOnly.payload.account.terms.version, TERMS_VERSION);
    assert.ok(emailOnly.payload.account.terms.acceptedAt);
    const emailSignin = await app.request("/api/session", { method: "POST", body: { username: "Marie.Dupont@example.test", password: "password" } });
    assert.equal(emailSignin.response.status, 200);
    const duplicateEmail = await app.request("/api/accounts", { method: "POST", body: { email: "marie.dupont@example.test", password: "other-password", termsAccepted: true } });
    assert.equal(duplicateEmail.response.status, 400);
    assert.equal(duplicateEmail.payload.error, "account could not be created");

    // The legal texts must be accepted explicitly.
    const noTerms = await app.request("/api/accounts", { method: "POST", body: { email: "without.terms@example.test", password: "password" } });
    assert.equal(noTerms.response.status, 400);
    assert.equal(noTerms.payload.error, "the terms must be accepted");
  } finally {
    await app.close();
  }
});

test("password changes revoke other sessions while preserving the requesting session", async () => {
  const app = await fixture();
  try {
    const created = await signUp(app.request, "teacher.password", "old-password");
    const second = await signIn(app.request, "teacher.password", "old-password");
    const changed = await app.request("/api/session/password", {
      method: "PUT",
      token: created.token,
      body: { current: "old-password", next: "new-password" }
    });
    assert.equal(changed.response.status, 200);
    assert.equal((await app.request("/api/session", { token: created.token })).response.status, 200);
    assert.equal((await app.request("/api/session", { token: second.token })).response.status, 401);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: "teacher.password", password: "old-password" } })).response.status, 401);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: "teacher.password", password: "new-password" } })).response.status, 200);
  } finally {
    await app.close();
  }
});

test("admin listing and password reset are protected, sanitized and revoke target sessions", async () => {
  const app = await fixture();
  try {
    const founder = await signIn(app.request);
    const teacher = await signUp(app.request, "teacher.admin", "before-reset");
    const teacherSecond = await signIn(app.request, "teacher.admin", "before-reset");
    const teacherState = await app.request("/api/state", { token: teacher.token });
    teacherState.payload.classes = [{ id: "7p", name: "7P", pupils: [{ id: "pupil", name: "Pupil" }] }];
    teacherState.payload.activeClassId = "7p";
    await app.request("/api/state", { method: "PUT", token: teacher.token, body: teacherState.payload });

    assert.equal((await app.request("/api/admin/accounts", { token: teacher.token })).response.status, 403);
    const listing = await app.request("/api/admin/accounts", { token: founder.token });
    assert.equal(listing.response.status, 200);
    const item = listing.payload.accounts.find((entry) => entry.id === teacher.account.id);
    assert.equal(item.pupilCount, 1);
    assert.equal(item.activeSessionCount, 2);
    assert.ok(item.createdAt);
    assert.ok(item.lastLoginAt);
    assert.deepEqual(Object.keys(item).sort(), ["activeSessionCount", "createdAt", "email", "id", "lastLoginAt", "pupilCount", "role", "username"]);
    assert.equal(JSON.stringify(listing.payload).includes("hash"), false);
    assert.equal(JSON.stringify(listing.payload).includes(teacher.token), false);

    assert.equal((await app.request(`/api/admin/accounts/${founder.account.id}/password`, {
      method: "PUT", token: founder.token, body: { password: "not-allowed" }
    })).response.status, 400);
    const reset = await app.request(`/api/admin/accounts/${teacher.account.id}/password`, {
      method: "PUT", token: founder.token, body: { password: "after-reset" }
    });
    assert.equal(reset.response.status, 200);
    assert.equal((await app.request("/api/session", { token: teacher.token })).response.status, 401);
    assert.equal((await app.request("/api/session", { token: teacherSecond.token })).response.status, 401);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: "teacher.admin", password: "after-reset" } })).response.status, 200);
  } finally {
    await app.close();
  }
});

test("scalar JSON is rejected and sign-in failures are counted per account, not per address", async () => {
  const app = await fixture({ rateLimit: { maxAttempts: 2, windowMs: 60_000 } });
  try {
    assert.equal((await app.request("/api/accounts", { method: "POST", rawBody: "42" })).response.status, 400);
    assert.equal((await app.request("/api/accounts", { method: "POST", rawBody: "null" })).response.status, 400);
    assert.equal((await app.request("/api/accounts", { method: "POST", body: { username: "blocked", password: "password" } })).response.status, 429);
  } finally {
    await app.close();
  }

  const signinApp = await fixture({ rateLimit: { maxAttempts: 2, windowMs: 60_000 } });
  try {
    const first = await signinApp.request("/api/session", { method: "POST", body: { username: "does.not.exist", password: "wrong" } });
    const second = await signinApp.request("/api/session", { method: "POST", body: { username: "does.not.exist", password: "wrong" } });
    const blocked = await signinApp.request("/api/session", { method: "POST", body: { username: "does.not.exist", password: "wrong" } });
    assert.equal(first.response.status, 401);
    assert.equal(second.response.status, 401);
    assert.equal(first.payload.error, second.payload.error);
    assert.equal(blocked.response.status, 429);
    // A blocked name must not block the classroom behind the same address: a
    // pupil who mistypes a password would otherwise lock every other account.
    const other = await signinApp.request("/api/session", { method: "POST", body: { username: FOUNDER.username, password: "wrong" } });
    assert.equal(other.response.status, 401);
    const founder = await signinApp.request("/api/session", { method: "POST", body: { username: FOUNDER.username, password: FOUNDER.password } });
    assert.equal(founder.response.status, 200);
  } finally {
    await signinApp.close();
  }
});

test("the account profile exposes the email identity and stays editable", async () => {
  const app = await fixture();
  try {
    const teacher = await (async () => {
      const created = await app.request("/api/accounts", { method: "POST", body: { email: "teacher.profile@example.test", password: "teacher-secret", termsAccepted: true } });
      assert.equal(created.response.status, 201);
      return created.payload;
    })();
    assert.equal(teacher.account.username, teacher.account.email);
    assert.equal(teacher.account.displayName, teacher.account.email.split("@")[0]);

    const renamed = await app.request("/api/account/profile", { method: "PUT", token: teacher.token, body: { displayName: "  Marie   Curie " } });
    assert.equal(renamed.response.status, 200);
    assert.equal(renamed.payload.account.displayName, "Marie Curie");

    const moved = await app.request("/api/account/profile", { method: "PUT", token: teacher.token, body: { email: "moved.profile@example.test" } });
    assert.equal(moved.response.status, 200);
    assert.equal(moved.payload.account.email, "moved.profile@example.test");
    assert.equal(moved.payload.account.username, "moved.profile@example.test");
    // The old identity no longer opens the account; the new one does.
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: "teacher.profile@example.test", password: "teacher-secret" } })).response.status, 401);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: "moved.profile@example.test", password: "teacher-secret" } })).response.status, 200);

    // Invalid and duplicate values are refused.
    assert.equal((await app.request("/api/account/profile", { method: "PUT", token: teacher.token, body: { email: "nope" } })).response.status, 400);
    // An array used to be coerced by String(): only a real string is an address.
    assert.equal((await app.request("/api/account/profile", { method: "PUT", token: teacher.token, body: { email: ["moved.profile@example.test"] } })).response.status, 400);
    const other = await signUp(app.request, "teacher.other");
    assert.equal((await app.request("/api/account/profile", { method: "PUT", token: teacher.token, body: { email: other.account.email } })).response.status, 409);
    assert.equal((await app.request("/api/account/profile", { method: "PUT", body: { displayName: "Anonymous" } })).response.status, 401);
  } finally { await app.close(); }
});

test("help requests land in a shared inbox for the admin console", async () => {
  const app = await fixture();
  try {
    const teacher = await signUp(app.request, "teacher.help");
    assert.equal((await app.request("/api/support/messages", { method: "POST", body: { message: "Help!" } })).response.status, 401);
    const sent = await app.request("/api/support/messages", { method: "POST", token: teacher.token, body: { category: "bug", subject: "  Login loop ", message: "  I cannot sign in.\n\n  Please help.  " } });
    assert.equal(sent.response.status, 201);
    assert.ok(sent.payload.id);
    const store = JSON.parse(fs.readFileSync(path.join(app.dataDir, "support-messages.json"), "utf8"));
    assert.equal(store.messages.length, 1);
    assert.equal(store.messages[0].message, "I cannot sign in.\n\nPlease help.");
    assert.equal(store.messages[0].subject, "Login loop");
    assert.equal(store.messages[0].status, "open");
    assert.equal(store.messages[0].email, teacher.account.email);
    assert.equal((await app.request("/api/support/messages", { method: "POST", token: teacher.token, body: { message: "   " } })).response.status, 400);
  } finally { await app.close(); }
});

function capturingMailer() {
  const sent = [];
  return { enabled: true, sent, async send(message) { sent.push(message); return { delivered: true }; } };
}

test("password recovery emails a single-use code that resets the password", async () => {
  const mailer = capturingMailer();
  const app = await fixture({ mailer });
  try {
    const teacher = await signUp(app.request, "teacher.reset", "before-reset");
    const second = await signIn(app.request, "teacher.reset", "before-reset");
    const requested = await app.request("/api/session/password/reset", { method: "POST", body: { email: teacher.account.email, lang: "fr" } });
    assert.equal(requested.response.status, 200);
    assert.equal(requested.payload.delivered, true);
    assert.equal(mailer.sent.length, 1);
    assert.equal(mailer.sent[0].to, teacher.account.email);
    const code = mailer.sent[0].text.match(/[0-9]{6}/)[0];

    assert.equal((await app.request("/api/session/password/reset/confirm", { method: "POST", body: { email: teacher.account.email, code: "000000", next: "after-reset" } })).response.status, 400);
    assert.equal((await app.request("/api/session/password/reset/confirm", { method: "POST", body: { email: teacher.account.email, code, next: "short" } })).response.status, 400);
    const confirmed = await app.request("/api/session/password/reset/confirm", { method: "POST", body: { email: teacher.account.email, code, next: "after-reset" } });
    assert.equal(confirmed.response.status, 200);
    // Sessions were revoked and the new password works.
    assert.equal((await app.request("/api/session", { token: teacher.token })).response.status, 401);
    assert.equal((await app.request("/api/session", { token: second.token })).response.status, 401);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: teacher.account.email, password: "after-reset" } })).response.status, 200);
    // The code cannot be replayed.
    assert.equal((await app.request("/api/session/password/reset/confirm", { method: "POST", body: { email: teacher.account.email, code, next: "replayed" } })).response.status, 400);

    // An unknown address still gets the same generic answer.
    const unknown = await app.request("/api/session/password/reset", { method: "POST", body: { email: "nobody@example.test" } });
    assert.equal(unknown.response.status, 200);
    assert.equal(mailer.sent.length, 1);
  } finally { await app.close(); }
});

test("recovery cannot address the founder account with an empty address", async () => {
  const mailer = capturingMailer();
  const app = await fixture({ mailer });
  try {
    // The founder account carries no address; a request without one used to
    // match it and write a reset code for the admin account.
    for (const body of [{}, { email: "" }, { email: "   " }, { email: ["someone@example.test"] }, { email: "nope" }]) {
      const refused = await app.request("/api/session/password/reset", { method: "POST", body });
      assert.equal(refused.response.status, 400, `recovery must refuse ${JSON.stringify(body)}`);
    }
    assert.equal(mailer.sent.length, 0);
    const index = JSON.parse(fs.readFileSync(path.join(app.dataDir, "accounts.json"), "utf8"));
    assert.ok(!Object.values(index.accounts).some((account) => account.passwordReset), "no reset code may be stored");
    const confirmed = await app.request("/api/session/password/reset/confirm", { method: "POST", body: { email: "", code: "123456", next: "hijacked-password" } });
    assert.equal(confirmed.response.status, 400);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: FOUNDER.username, password: "hijacked-password" } })).response.status, 401);
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: FOUNDER.username, password: FOUNDER.password } })).response.status, 200);
  } finally { await app.close(); }
});

test("an address is compared in one canonical form", async () => {
  const mailer = capturingMailer();
  const app = await fixture({ mailer });
  try {
    // A zero-width space left by a copy and paste must not create a second
    // account next to the real one.
    const created = await app.request("/api/accounts", { method: "POST", body: { email: "classe\u200b@example.test", password: "teacher-secret", termsAccepted: true } });
    assert.equal(created.response.status, 201);
    assert.equal(created.payload.account.email, "classe@example.test");
    const signin = await app.request("/api/session", { method: "POST", body: { username: "classe@example.test", password: "teacher-secret" } });
    assert.equal(signin.response.status, 200);

    // Precomposed and decomposed accents are the same address: signing in works
    // and a second account cannot be opened next to the first.
    const accented = await app.request("/api/accounts", { method: "POST", body: { email: "\u00e9l\u00e8ve@example.test", password: "teacher-secret", termsAccepted: true } });
    assert.equal(accented.response.status, 201);
    const decomposed = "e\u0301le\u0300ve@example.test";
    assert.equal((await app.request("/api/session", { method: "POST", body: { username: decomposed, password: "teacher-secret" } })).response.status, 200);
    const duplicate = await app.request("/api/accounts", { method: "POST", body: { email: decomposed, password: "other-secret", termsAccepted: true } });
    assert.equal(duplicate.response.status, 400);
    // Recovery follows the same rule: the code goes to the canonical address.
    const recovered = await app.request("/api/session/password/reset", { method: "POST", body: { email: decomposed } });
    assert.equal(recovered.response.status, 200);
    assert.equal(mailer.sent.at(-1)?.to, "\u00e9l\u00e8ve@example.test");
  } finally { await app.close(); }
});

test("the latest account index can be recovered from its atomic backup", async () => {
  const app = await fixture();
  try {
    const teacher = await signUp(app.request, "teacher.recovery");
    fs.writeFileSync(path.join(app.dataDir, "accounts.json"), "broken", "utf8");
    const recovered = await app.request("/api/session", {
      method: "POST",
      body: { username: "teacher.recovery", password: "teacher-secret" }
    });
    assert.equal(recovered.response.status, 200);
    assert.equal(recovered.payload.account.id, teacher.account.id);

    fs.rmSync(path.join(app.dataDir, "accounts.json"));
    const recoveredAfterDeletion = await app.request("/api/session", {
      method: "POST",
      body: { username: "teacher.recovery", password: "teacher-secret" }
    });
    assert.equal(recoveredAfterDeletion.response.status, 200);
    assert.equal(recoveredAfterDeletion.payload.account.id, teacher.account.id);
  } finally {
    await app.close();
  }
});

test("concurrent sign-ups keep every account and every issued token", async () => {
  const app = await fixture();
  try {
    const bodies = Array.from({ length: 6 }, (_, index) => ({
      email: `parallel${index}@example.test`,
      password: "teacher-secret",
      termsAccepted: true
    }));
    const created = await Promise.all(bodies.map((body) => app.request("/api/accounts", { method: "POST", body })));
    assert.deepEqual(created.map(({ response }) => response.status), bodies.map(() => 201));
    for (const { payload } of created) {
      const session = await app.request("/api/session", { token: payload.token });
      assert.equal(session.response.status, 200);
      assert.equal(session.payload.account.id, payload.account.id);
    }
    const signin = await app.request("/api/session", { method: "POST", body: { username: bodies[0].email, password: "teacher-secret" } });
    assert.equal(signin.response.status, 200);
  } finally {
    await app.close();
  }
});

test("a burst of parallel sign-in attempts is capped per address", async () => {
  // The ceiling is lowered so the test does not have to hash 200 passwords:
  // what matters is that the guard reserves its slots at admission, before any
  // of the parallel attempts has failed.
  const app = await fixture({ signinBurst: { maxAttempts: 10, windowMs: 5 * 60_000 } });
  try {
    const attempts = await Promise.all(Array.from({ length: 70 }, (_, index) =>
      app.request("/api/session", { method: "POST", body: { username: FOUNDER.username, password: `wrong-${index}` } })));
    const refused = attempts.filter(({ response }) => response.status === 429).length;
    assert.ok(refused >= 5, `the burst guard must refuse part of 70 parallel attempts, refused ${refused}`);
  } finally {
    await app.close();
  }
});

test("a suspension that lands during a sign-in is neither undone nor bypassed", async () => {
  const app = await fixture({ consoleKey: "k".repeat(40) });
  try {
    const created = await app.request("/api/accounts", { method: "POST", body: { email: "suspend.me@example.test", password: "teacher-secret", termsAccepted: true } });
    assert.equal(created.response.status, 201);
    const id = created.payload.account.id;
    const [login, suspension] = await Promise.all([
      app.request("/api/session", { method: "POST", body: { username: "suspend.me@example.test", password: "teacher-secret" } }),
      fetch(`${app.base}/api/console/accounts/${id}`, {
        method: "PATCH",
        headers: { "X-Console-Key": "k".repeat(40), "Content-Type": "application/json" },
        body: JSON.stringify({ status: "suspended" })
      })
    ]);
    assert.equal(suspension.status, 200);
    const stored = JSON.parse(fs.readFileSync(path.join(app.dataDir, "accounts.json"), "utf8")).accounts[id];
    assert.equal(stored.status, "suspended", "the sign-in must not write back a stale active account");
    if (login.response.status === 200) {
      const late = await app.request("/api/session", { token: login.payload.token });
      assert.equal(late.response.status, 401, "a token issued around the suspension must not survive it");
    }
    const blocked = await app.request("/api/session", { method: "POST", body: { username: "suspend.me@example.test", password: "teacher-secret" } });
    assert.notEqual(blocked.response.status, 200);
  } finally {
    await app.close();
  }
});

test("the founder role follows the account, not a name that can be freed", async () => {
  const app = await fixture();
  try {
    const founder = await signIn(app.request);
    assert.equal(founder.account.role, "admin");
    const moved = await app.request("/api/account/profile", { method: "PUT", token: founder.token, body: { email: "moved.founder@example.test" } });
    assert.equal(moved.response.status, 200);
    const again = await app.request("/api/session", { method: "POST", body: { username: "moved.founder@example.test", password: FOUNDER.password } });
    assert.equal(again.response.status, 200);
    assert.equal(again.payload.account.role, "admin");
    const squatter = await app.request("/api/accounts", {
      method: "POST",
      body: { username: FOUNDER.username, email: "squatter@example.test", password: "teacher-secret", termsAccepted: true }
    });
    assert.equal(squatter.response.status, 400);
  } finally {
    await app.close();
  }
});

test("a directory without its trailing slash is redirected, and static files revalidate", async () => {
  const app = await fixture();
  try {
    const directory = await fetch(`${app.base}/assets/characters-refined`, { redirect: "manual" });
    assert.equal(directory.status, 301);
    assert.equal(directory.headers.get("location"), "./characters-refined/");
    const behindRelay = new URL(directory.headers.get("location"), "https://www.thomaswunsche.com/classodyssey/assets/characters-refined");
    assert.equal(behindRelay.pathname, "/classodyssey/assets/characters-refined/");

    const first = await fetch(`${app.base}/src/odyssey.css`);
    assert.equal(first.status, 200);
    const etag = first.headers.get("etag");
    assert.ok(etag, "a static file must carry a validator");
    assert.ok(first.headers.get("last-modified"));
    const revalidated = await fetch(`${app.base}/src/odyssey.css`, { headers: { "If-None-Match": etag } });
    assert.equal(revalidated.status, 304);
    assert.equal(await revalidated.text(), "");
  } finally {
    await app.close();
  }
});

test("private directories and file-like paths never redirect, and validators follow the RFC", async () => {
  const app = await fixture();
  try {
    // A redirect on a private directory would confirm that it exists.
    for (const route of ["/.git", "/server/data", "/tests", "/assets"]) {
      const response = await fetch(`${app.base}${route}`, { redirect: "manual" });
      assert.equal(response.status, 404, `${route} must be a plain 404`);
    }
    // Only a directory the server would actually serve may redirect.
    const directory = await fetch(`${app.base}/assets/characters-refined?x=1`, { redirect: "manual" });
    assert.equal(directory.status, 301);
    assert.equal(directory.headers.get("location"), "./characters-refined/?x=1");

    // A file is not a directory, and /index.html keeps its query on the way to /.
    assert.equal((await fetch(`${app.base}/index.html/`, { redirect: "manual" })).status, 404);
    const root = await fetch(`${app.base}/index.html?ref=eleve`, { redirect: "manual" });
    assert.equal(root.status, 301);
    assert.equal(root.headers.get("location"), "./?ref=eleve");

    const first = await fetch(`${app.base}/src/odyssey.css`);
    const lastModified = first.headers.get("last-modified");
    const etag = first.headers.get("etag");
    assert.ok(lastModified && etag);
    assert.equal((await fetch(`${app.base}/src/odyssey.css`, { headers: { "If-Modified-Since": lastModified } })).status, 304);
    assert.equal((await fetch(`${app.base}/src/odyssey.css`, { headers: { "If-None-Match": "*" } })).status, 304);
    const older = new Date(Date.parse(lastModified) - 60_000).toUTCString();
    assert.equal((await fetch(`${app.base}/src/odyssey.css`, { headers: { "If-Modified-Since": older } })).status, 200);
    // If-None-Match wins over a stale If-Modified-Since.
    assert.equal((await fetch(`${app.base}/src/odyssey.css`, { headers: { "If-None-Match": etag, "If-Modified-Since": older } })).status, 304);

    assert.equal((await fetch(`${app.base}/src/absent-module.mjs`)).headers.get("cache-control"), "no-store");

    const notAllowed = await fetch(`${app.base}/index.html`, { method: "POST" });
    assert.equal(notAllowed.status, 405);
    assert.equal(notAllowed.headers.get("allow"), "GET, HEAD");

    // An unparsable request target must be a 400, not an unhandled TypeError.
    const status = await new Promise((resolve, reject) => {
      const socket = net.connect(Number(new URL(app.base).port), "127.0.0.1", () => {
        socket.write("GET http:// HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n");
      });
      let raw = "";
      socket.on("data", (chunk) => { raw += chunk; });
      socket.on("end", () => resolve(Number(raw.split(" ")[1])));
      socket.on("error", reject);
    });
    assert.equal(status, 400);
  } finally {
    await app.close();
  }
});

test("a deeply nested state body is refused instead of failing the writer", async () => {
  const app = await fixture();
  try {
    const founder = await signIn(app.request);
    const deep = `{"a":`.repeat(5000) + "1" + "}".repeat(5000);
    const body = `{"revision":0,"classes":[],"events":[],"deep":${deep}}`;
    const response = await fetch(`${app.base}/api/state`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Session-Token": founder.token, Cookie: app.cookieFor(founder.token) },
      body
    });
    assert.equal(response.status, 400);
    assert.equal((await app.request("/api/health")).response.status, 200);
  } finally {
    await app.close();
  }
});

test("a failing state write neither grows the backup folder nor loses the newest snapshot", async () => {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-state-"));
  try {
    const api = createApi({ dataDir, founderUsername: FOUNDER.username, founderPassword: FOUNDER.password, maxBackups: 2 });
    api.bootstrapAccounts();
    const index = api.readAccounts();
    const accountId = Object.keys(index.accounts)[0];
    const directory = api.accountDirectory(accountId);
    const state = (revision) => ({ revision, activeClassId: null, selectedPupilId: null, selectMode: false, selectedPupilIds: [], classes: [], events: [] });
    const countBackups = () => fs.readdirSync(path.join(directory, "backups")).filter((name) => name.startsWith("state-")).length;

    for (let revision = 1; revision <= 4; revision += 1) api.writeState(directory, state(revision));
    assert.equal(countBackups(), 2);
    assert.equal(api.readState(directory).revision, 4);

    // A circular document cannot be serialised: the write fails, the caps must
    // still hold and the newest usable snapshot must stay.
    const circular = state(9);
    circular.self = circular;
    for (let attempt = 0; attempt < 6; attempt += 1) assert.throws(() => api.writeState(directory, circular));
    assert.equal(countBackups(), 2);
    assert.equal(api.readState(directory).revision, 4);

    // A truncated state.json is recovered from the newest backup, and said so.
    fs.writeFileSync(path.join(directory, "state.json"), "{ truncated");
    assert.equal(api.readState(directory).revision, 4);
  } finally {
    fs.rmSync(dataDir, { recursive: true, force: true });
  }
});
