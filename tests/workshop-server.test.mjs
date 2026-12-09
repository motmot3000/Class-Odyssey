/* The workshop server is a lab tool, but it listens on every interface by
 * default: its allowlist must be checked on real HTTP requests, not on the
 * source text. A prefix match on the raw URL served .env through %2f. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import test from "node:test";

function startWorkshop() {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ["tools/serve-items-3d.mjs"], {
      cwd: new URL("..", import.meta.url),
      env: { ...process.env, PORT: "0", HOST: "127.0.0.1" },
      stdio: ["ignore", "pipe", "pipe"]
    });
    const stop = () => child.kill();
    let output = "";
    const timer = setTimeout(() => {
      stop();
      reject(new Error(`workshop server did not start: ${output}`));
    }, 8000);
    child.stdout.on("data", (chunk) => {
      output += chunk;
      const match = output.match(/http:\/\/localhost:(\d+)\//);
      if (match) {
        clearTimeout(timer);
        resolve({ base: `http://127.0.0.1:${match[1]}`, stop });
      }
    });
    child.on("error", reject);
  });
}

test("the workshop server serves its own assets and refuses paths that climb out", async () => {
  const workshop = await startWorkshop();
  try {
    const status = async (path) => (await fetch(`${workshop.base}${path}`, { redirect: "manual" })).status;
    assert.equal(await status("/items-3d.html"), 200);
    assert.equal(await status("/assets/pets/catalogue.glb"), 200);
    // The page's reference link downloads the delivered base bodies only.
    assert.equal(await status("/assets/characters-base/boy-medium.glb"), 200);
    assert.equal(await status("/assets/characters-base/girl-medium.glb"), 200);
    assert.equal(await status("/assets/characters-base/base-characters.blend"), 404);
    assert.equal(await status("/assets/characters-base/manifest.json"), 404);
    for (const escape of [
      "/package.json",
      "/.env",
      "/server/server.mjs",
      "/assets/pets/%2f..%2f..%2fpackage.json",
      "/assets/pets/..%2f..%2f.env",
      "/assets/brand/%2f..%2f..%2fserver%2fserver.mjs"
    ]) {
      assert.equal(await status(escape), 404, `${escape} must not be served`);
    }
    assert.equal((await fetch(`${workshop.base}/items-3d.html`, { method: "POST" })).status, 405);
  } finally {
    workshop.stop();
  }
});
