import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { createGameServer } from "../server/server.mjs";
import { createConsoleServer } from "../admin-console/server.mjs";

const KEY = "test-key-0123456789-0123456789-0123456789";

async function listen(server) {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${server.address().port}`;
}

test("the local console controls real accounts without exposing credentials", async (t) => {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "odyssey-console-"));
  const backend = createGameServer({ dataDir, consoleKey: KEY, founderUsername: "founder.test", founderPassword: "founder-secret" });
  const remote = await listen(backend);
  const consoleServer = createConsoleServer({ apiUrl: remote, key: KEY });
  const local = await listen(consoleServer);
  const restrictedServer = createConsoleServer({ apiUrl: remote, key: KEY, host: "0.0.0.0", allowedCidr: [10, 20, 0, 0].join(".") + "/16" });
  const restrictedLocal = await listen(restrictedServer);
  t.after(async () => {
    await new Promise((resolve) => restrictedServer.close(resolve));
    await new Promise((resolve) => consoleServer.close(resolve));
    await new Promise((resolve) => backend.close(resolve));
    fs.rmSync(dataDir, { recursive: true, force: true });
  });
  const post = (url, body) => fetch(`${remote}${url}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  // A session is its token plus the HttpOnly bind cookie issued with it.
  const sessionHeaders = async (response) => {
    const bind = response.headers.getSetCookie().find((value) => value.startsWith("classodyssey_bind="));
    return { "X-Session-Token": (await response.json()).token, Cookie: bind.split(";")[0] };
  };
  const signupResponse = await post("/api/accounts", { username: "teacher.one", displayName: "Classe Une", email: "one@example.test", password: "teacher-secret", termsAccepted: true });
  const signup = await signupResponse.clone().json();
  const signupSession = await sessionHeaders(signupResponse);
  const id = signup.account.id;
  fs.writeFileSync(path.join(dataDir, "support-messages.json"), JSON.stringify({ messages: [{ id: "0123456789abcdef", at: "2026-09-24T18:00:00.000Z", status: "open", note: "", accountId: id, username: "teacher.one", displayName: "Classe Une", email: "one@example.test", category: "bug", subject: "Un souci", message: "Besoin d’aide" }] }));
  const founder = await (await post("/api/session", { username: "founder.test", password: "founder-secret" })).json();
  const headers = { Origin: local, "Content-Type": "application/json" };
  const call = (route, method, body, custom = headers) => fetch(`${local}${route}`, { method, headers: custom, body: body === undefined ? undefined : JSON.stringify(body) });

  assert.equal((await fetch(`${remote}/api/console/overview`)).status, 401);
  assert.equal((await fetch(`${restrictedLocal}/api/overview`)).status, 200);
  assert.equal((await fetch(`${remote}/admin-console/index.html`)).status, 404);
  const reboundStatus = await new Promise((resolve, reject) => {
    http.get(local, { headers: { Host: "rebound.example" } }, (response) => { response.resume(); resolve(response.statusCode); }).on("error", reject);
  });
  assert.equal(reboundStatus, 403);
  assert.equal((await call(`/api/accounts/${id}`, "PATCH", { status: "suspended" }, { ...headers, Origin: "http://evil.example" })).status, 403);
  assert.equal((await call(`/api/accounts/${founder.account.id}`, "DELETE", { confirmUsername: "founder.test" })).status, 403);

  const listed = await (await fetch(`${local}/api/overview`)).json();
  const teacher = listed.accounts.find((item) => item.id === id);
  assert.equal(teacher.email, "one@example.test");
  assert.equal(teacher.recentAccesses[0].ip, "127.0.0.1");
  assert.equal(teacher.recentAccesses[0].location, null);
  assert.equal(listed.geoipAvailable, false);
  assert.equal(listed.subscriptionsAvailable, false);
  assert.equal(listed.supportUnread, 1);
  assert.equal(JSON.stringify(listed).includes("scrypt$"), false);
  assert.equal(JSON.stringify(listed).includes(signup.token), false);
  assert.equal(JSON.stringify(listed).includes("teacher-secret"), false);

  assert.equal((await fetch(`${remote}/api/console/support`)).status, 401);
  const inbox = await (await fetch(`${local}/api/support`)).json();
  assert.equal(inbox.unread, 1);
  assert.equal(inbox.messages[0].subject, "Un souci");
  assert.equal((await call("/api/support/0123456789abcdef", "PATCH", { status: "other" })).status, 400);
  const updatedSupport = await (await call("/api/support/0123456789abcdef", "PATCH", { status: "read", note: "Réponse en cours" })).json();
  assert.equal(updatedSupport.message.status, "read");
  assert.equal((await fetch(`${local}/api/overview`).then((response) => response.json())).supportUnread, 0);

  assert.equal((await call(`/api/accounts/${id}`, "PATCH", { role: "admin" })).status, 400);
  assert.equal((await call(`/api/accounts/${id}`, "PATCH", { displayName: "Nouvelle classe", moderationNote: "À suivre" })).status, 200);
  assert.equal((await fetch(`${remote}/api/session`, { headers: signupSession })).status, 200);
  assert.equal((await call(`/api/accounts/${id}`, "PATCH", { status: "suspended" })).status, 200);
  assert.equal((await fetch(`${remote}/api/session`, { headers: signupSession })).status, 401);
  assert.equal((await post("/api/session", { username: "teacher.one", password: "teacher-secret" })).status, 401);
  assert.equal((await call(`/api/accounts/${id}`, "PATCH", { status: "active" })).status, 200);
  const relog = await sessionHeaders(await post("/api/session", { username: "teacher.one", password: "teacher-secret" }));
  assert.ok(relog["X-Session-Token"]);
  assert.equal((await fetch(`${remote}/api/session`, { headers: relog })).status, 200);
  assert.equal((await call(`/api/accounts/${id}/sessions`, "DELETE")).status, 200);
  assert.equal((await fetch(`${remote}/api/session`, { headers: relog })).status, 401);
  assert.equal((await call(`/api/accounts/${id}`, "DELETE", { confirmUsername: "wrong" })).status, 400);
  assert.equal((await call(`/api/accounts/${id}`, "DELETE", { confirmUsername: "teacher.one" })).status, 200);
  assert.equal(fs.existsSync(path.join(dataDir, "accounts", id)), false);
  assert.equal((await fetch(`${local}/api/overview`).then((response) => response.json())).accounts.some((item) => item.id === id), false);
  const audit = await (await fetch(`${local}/api/audit`)).json();
  assert.ok(audit.entries.some((item) => item.accountId === id && item.action === "account.deleted"));
  assert.equal(JSON.stringify(audit).includes("one@example.test"), false);
});

test("the console answers 400 to a malformed request URL and keeps serving", async (t) => {
  const consoleServer = createConsoleServer({ apiUrl: "http://127.0.0.1:9", key: KEY });
  const local = await listen(consoleServer);
  t.after(() => new Promise((resolve) => consoleServer.close(resolve)));
  const status = (route) => new Promise((resolve, reject) => {
    http.get(`${local}${route}`, (response) => { response.resume(); resolve(response.statusCode); }).on("error", reject);
  });

  assert.equal(await status("//"), 400);
  assert.equal(await status("/"), 200);
});

test("the console accepts configured host names and several client ranges", async (t) => {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "odyssey-console-hosts-"));
  const backend = createGameServer({ dataDir, consoleKey: KEY, founderUsername: "founder.test", founderPassword: "founder-secret" });
  const remote = await listen(backend);
  const named = createConsoleServer({ apiUrl: remote, key: KEY, allowedHosts: "Desk.Tailnet.example, desk", allowedCidr: "100.64.0.10/32, 100.64.0.11/32" });
  const local = await listen(named);
  t.after(async () => {
    await new Promise((resolve) => named.close(resolve));
    await new Promise((resolve) => backend.close(resolve));
    fs.rmSync(dataDir, { recursive: true, force: true });
  });
  const status = (base, headers, method = "GET", route = "/api/overview") => new Promise((resolve, reject) => {
    http.request(`${base}${route}`, { method, headers }, (response) => { response.resume(); resolve(response.statusCode); }).on("error", reject).end();
  });

  assert.equal(await status(local, { Host: "desk.tailnet.example:5191" }), 200);
  assert.equal(await status(local, { Host: "DESK" }), 200);
  assert.equal(await status(local, { Host: "other.tailnet.example" }), 403);
  const unknownAccount = "/api/accounts/0123456789abcdef01234567/sessions";
  assert.equal(await status(local, { Host: "desk.tailnet.example:5191", Origin: "http://evil.example" }, "DELETE", unknownAccount), 403);
  assert.equal(await status(local, { Host: "desk.tailnet.example:5191", Origin: "http://desk.tailnet.example:5191" }, "DELETE", unknownAccount), 404);

  const common = { apiUrl: remote, key: KEY };
  assert.throws(() => createConsoleServer({ ...common, allowedCidr: "100.64.0.10/32,nope" }), /CONSOLE_ALLOWED_CIDR/);
  assert.throws(() => createConsoleServer({ ...common, allowedHosts: "bad host" }), /CONSOLE_ALLOWED_HOSTS/);
  // Tailscale and many school networks hand out IPv6 addresses.
  assert.doesNotThrow(() => createConsoleServer({ ...common, allowedCidr: "fd7a:115c:a1e0::/48, 100.64.0.0/10" }));
  assert.throws(() => createConsoleServer({ ...common, allowedCidr: "fd7a:115c:a1e0::/129" }), /CONSOLE_ALLOWED_CIDR/);

  const external = Object.values(os.networkInterfaces()).flat().find((address) => address && address.family === "IPv4" && !address.internal)?.address;
  await t.test("a client outside every listed range is refused", { skip: !external && "no non-loopback IPv4 address" }, async (sub) => {
    const listed = createConsoleServer({ ...common, host: "0.0.0.0", allowedCidr: `203.0.113.7/32, ${external}/32` });
    const unlisted = createConsoleServer({ ...common, host: "0.0.0.0", allowedCidr: "203.0.113.7/32, 198.51.100.0/24" });
    const open = async (server) => {
      // Bind the one interface the assertion talks to, not every interface of
      // the machine: the admin console has no business listening wider.
      await new Promise((resolve) => server.listen(0, external, resolve));
      return `http://${external}:${server.address().port}`;
    };
    sub.after(async () => {
      await new Promise((resolve) => listed.close(resolve));
      await new Promise((resolve) => unlisted.close(resolve));
    });
    assert.equal(await status(await open(listed), {}), 200);
    assert.equal(await status(await open(unlisted), {}), 403);
  });

  const external6 = Object.values(os.networkInterfaces()).flat().find((address) => address && address.family === "IPv6" && !address.internal && !address.address.startsWith("fe80"))?.address;
  await t.test("an IPv6 client is matched against IPv6 ranges and its bracketed Host", { skip: !external6 && "no global IPv6 address" }, async (sub) => {
    const listed = createConsoleServer({ ...common, host: external6, allowedCidr: `${external6}/128` });
    const unlisted = createConsoleServer({ ...common, host: external6, allowedCidr: "fd00:dead:beef::/48" });
    const open = async (server) => {
      await new Promise((resolve) => server.listen(0, external6, resolve));
      return `http://[${external6}]:${server.address().port}`;
    };
    sub.after(async () => {
      await new Promise((resolve) => listed.close(resolve));
      await new Promise((resolve) => unlisted.close(resolve));
    });
    assert.equal(await status(await open(listed), {}), 200);
    assert.equal(await status(await open(unlisted), {}), 403);
  });
});
