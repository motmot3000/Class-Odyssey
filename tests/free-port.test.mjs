import assert from "node:assert/strict";
import net from "node:net";
import test from "node:test";
import { isPortFree, pickPort } from "../tools/free-port.mjs";

async function occupy(host) {
  const server = net.createServer();
  await new Promise((resolve) => server.listen(0, host, resolve));
  return { server, port: server.address().port };
}

test("a free preferred port is kept and a busy one is skipped", async (t) => {
  const busy = await occupy("0.0.0.0");
  t.after(() => new Promise((resolve) => busy.server.close(resolve)));

  assert.equal(await isPortFree(busy.port, "127.0.0.1"), false);
  const picked = await pickPort(busy.port, "127.0.0.1");
  assert.ok(picked > busy.port && picked < busy.port + 50);
  assert.equal(await isPortFree(picked, "127.0.0.1"), true);
  assert.equal(await pickPort(picked, "127.0.0.1"), picked);
});

test("a port listed as taken is never returned", async () => {
  const first = await pickPort(40000, "127.0.0.1");
  const second = await pickPort(first, "127.0.0.1", { taken: [first] });
  assert.notEqual(second, first);
  assert.ok(second > first);
  await assert.rejects(pickPort(first, "127.0.0.1", { attempts: 1, taken: [first] }), /No free port/);
});
