import http from 'node:http';
import { createReadStream } from 'node:fs';
import { realpath, stat } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const types = { '.html': 'text/html', '.css': 'text/css', '.mjs': 'text/javascript', '.js': 'text/javascript', '.json': 'application/json', '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp', '.glb': 'model/gltf-binary', '.blend': 'application/octet-stream' };
const server = http.createServer(async (req, res) => {
  try {
    if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405).end(); return; }
    const url = new URL(req.url, 'http://localhost');
    const requested = decodeURIComponent(url.pathname === '/' ? '/items-3d.html' : url.pathname);
    // The workshop shows the deployed avatars, so the live base characters
    // (assets/character-stylized) must be servable next to the baked items.
    const file = await realpath(path.resolve(root, `.${requested}`));
    // Match the resolved path, never the requested one: a prefix check on the
    // raw URL let %2f climb out of assets/ and serve .env or the server sources
    // on a lab server that listens on every interface.
    const canonical = "/" + path.relative(root, file).split(path.sep).join("/");
    // The reference link downloads the two delivered base bodies, nothing else
    // from assets/characters-base.
    const allowed = canonical === "/items-3d.html" || canonical === "/src/items-3d.css" || canonical === "/src/titles.css"
      || /^\/assets\/characters-base\/(boy|girl)-medium\.glb$/.test(canonical)
      || ["/assets/items-3d/", "/assets/character-stylized/", "/assets/pets/", "/assets/brand/"].some((prefix) => canonical.startsWith(prefix));
    if (!allowed || !(await stat(file)).isFile()) { res.writeHead(404).end('Not found'); return; }
    const info = await stat(file);
    res.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream', 'Content-Length': info.size, 'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff' });
    if (req.method === 'HEAD') res.end();
    // Stream the 200 MB catalogues instead of buffering one copy per request.
    else createReadStream(file).on('error', () => res.destroy()).pipe(res);
  } catch { res.writeHead(404).end('Not found'); }
});
const port = Number(process.env.PORT || 5201);
server.listen(port, process.env.HOST || '0.0.0.0', () => console.log(`Atelier items 3D : http://localhost:${server.address().port}/items-3d.html`));
