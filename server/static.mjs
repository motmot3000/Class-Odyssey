import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { Writable } from "node:stream";
import { pipeline } from "node:stream/promises";
import zlib from "node:zlib";

const MIME = {
  ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8", ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
  ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
  ".webp": "image/webp", ".glb": "model/gltf-binary", ".ico": "image/x-icon",
  ".xml": "application/xml; charset=utf-8", ".txt": "text/plain; charset=utf-8",
  ".webmanifest": "application/manifest+json; charset=utf-8",
  ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf"
};
const CACHEABLE_IMAGES = new Set([".svg", ".jpg", ".jpeg", ".png", ".webp", ".ico"]);
const CACHEABLE_STATIC = new Set([".xml", ".txt", ".webmanifest", ".woff2", ".woff", ".ttf", ".otf"]);

// Only the canonical origin may be indexed. The personal relay path on
// thomaswunsche.com and any legacy host stay fully usable for their owners
// but are answered with `X-Robots-Tag: noindex`, so Class Odyssey is
// referenced exclusively under https://classodyssey.com/.
const CANONICAL_ORIGIN = "https://classodyssey.com";

// Public pages meant for search engines, with their canonical URL. Every other
// HTML page (workshops, prototypes) stays reachable but is answered with
// `X-Robots-Tag: noindex`.
const CANONICAL_PAGES = new Map([
  ["index.html", `${CANONICAL_ORIGIN}/`],
  ...[
    "gamification.html",
    "gamification-en.html",
    "gamifier-sa-classe.html",
    "ludification-jeux-en-classe.html",
    "gamification-cours-anglais.html"
  ].map((page) => [page, `${CANONICAL_ORIGIN}/${page}`])
]);

// Files served from the project root: the public pages, the workshops (noindex)
// and the crawler files. Everything else comes from assets/ or src/.
const ENTRIES = new Set([
  ...CANONICAL_PAGES.keys(),
  "items-3d.html", "character-lab.html", "character-detail-study.html",
  "robots.txt", "sitemap.xml", "llms.txt"
]);

const CANONICAL_HOSTS = new Set(["classodyssey.com", "www.classodyssey.com", "localhost", "127.0.0.1", "[::1]"]);

/* Content-Security-Policy of the HTML pages. Scripts are this origin's files,
 * and an inline script runs only when its sha256 is that of a script written
 * in the page file itself: markup injected at runtime cannot execute. The
 * templates set style attributes, hence 'unsafe-inline' for styles only.
 * GLTFLoader unpacks the catalogue textures into blob: URLs and reads them with
 * fetch, or as images where createImageBitmap is missing. */
const PAGE_POLICY = {
  "default-src": "'self'",
  "script-src": "'self'",
  "style-src": "'self' 'unsafe-inline'",
  "img-src": "'self' data: blob:",
  "connect-src": "'self' blob:",
  "object-src": "'none'",
  "base-uri": "'none'",
  "form-action": "'self'",
  "frame-ancestors": "'self'"
};

/* Google Analytics, which the consent manager loads only once the visitor
 * accepts it (assets/consent/tarteaucitron-init.js): Google's list for GA4
 * without the advertising features, on the pages embedding that manager. */
const ANALYTICS_POLICY = {
  "script-src": "https://www.googletagmanager.com",
  "img-src": "https://www.googletagmanager.com https://*.google-analytics.com",
  "connect-src": "https://www.googletagmanager.com https://*.google-analytics.com https://*.google.com"
};

/* The pages that show the hero decode the meshopt-compressed runtime catalogue
 * with three.js's WebAssembly decoder. 'wasm-unsafe-eval' lets them compile
 * WebAssembly and nothing else: eval and injected scripts stay blocked. */
const WEBASSEMBLY_PAGES = new Set(["index.html", "items-3d.html"]);

const policies = new Map();
function pagePolicy(file, relative, etag) {
  const cached = policies.get(file);
  if (cached?.etag === etag) return cached.policy;
  // Browsers hash the script text once the HTML parser has turned CRLF into
  // LF. JSON-LD is data, never executed: it needs no hash.
  const html = fs.readFileSync(file, "utf8").replace(/\r\n?/g, "\n");
  const hashes = new Set();
  for (const [, attributes, source] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script/gi)) {
    if (/(?:^|\s)src\s*=/i.test(attributes) || /(?:^|\s)type\s*=\s*["']?[^"'\s>]*json/i.test(attributes)) continue;
    hashes.add(`'sha256-${crypto.createHash("sha256").update(source).digest("base64")}'`);
  }
  // Google's origins are allowed on a page exactly when it embeds the consent
  // manager: every page that can load Analytics, and no other.
  const extra = html.includes("tarteaucitron") ? ANALYTICS_POLICY : {};
  const webAssembly = WEBASSEMBLY_PAGES.has(relative) ? "'wasm-unsafe-eval'" : null;
  const policy = Object.entries(PAGE_POLICY)
    .map(([directive, sources]) => [directive, sources, ...(directive === "script-src" ? [webAssembly, ...hashes] : []), extra[directive]].filter(Boolean).join(" "))
    .join("; ");
  policies.set(file, { etag, policy });
  return policy;
}

function inside(root, target) {
  const relative = path.relative(root, target);
  return relative === "" || (relative !== ".." && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative));
}

/** Hash routing needs no catch-all HTML fallback. A missing JS/GLB/image must
 * be a 404 so callers can show recovery UI instead of trying to parse HTML.
 * Resolve symlinks before serving anything; an assets/ alias must not expose
 * account data, server sources, dotfiles, or files outside the public tree.
 */
/* Blender sources, build scripts and design files live next to the assets they
 * produce; they are build inputs, not downloads: 364 MB of .blend were being
 * served, and a .py or a .psd has no business leaving the machine either. */
const PRIVATE_ASSET_EXTENSIONS = new Set([".blend", ".blend1", ".py", ".psd", ".exr"]);

/* One Range header, one extent: multi-range responses would need multipart
 * bodies for no caller we have. Returns null for a full body, the resolved
 * extent for a 206, or "invalid" for a 416. `If-Range` keeps a resumable
 * download honest when the file changed since the first attempt. */
function parseRange(header, size, ifRange, etag, lastModified) {
  if (typeof header !== "string" || !header.trim()) return null;
  if (ifRange) {
    const candidate = String(ifRange).trim();
    const stillValid = candidate === etag || candidate === lastModified;
    if (!stillValid) return null;
  }
  const match = header.trim().match(/^bytes=(\d*)-(\d*)$/);
  if (!match) return null;
  const [, rawStart, rawEnd] = match;
  if (!rawStart && !rawEnd) return null;
  if (!rawStart) {
    // A suffix range asks for the last N bytes.
    const length = Number(rawEnd);
    if (!Number.isFinite(length) || length <= 0) return "invalid";
    return { start: Math.max(0, size - length), end: size - 1 };
  }
  const start = Number(rawStart);
  const end = rawEnd ? Number(rawEnd) : size - 1;
  if (!Number.isFinite(start) || start >= size || end < start) return "invalid";
  return { start, end: Math.min(end, size - 1) };
}

/* A model can ship precompressed next to itself (`model.glb.br`, `.gz`): the
 * catalogues are tens of megabytes and the reverse proxy only compresses on
 * the fly, at a lower ratio and without Brotli. A copy is served only after
 * it was checked to decode to the current file, so a sibling left over from
 * an earlier build never ships old bytes. Each copy is its own representation
 * with its own validator, so Range, If-Range and 304 keep their meaning. */
const PRECOMPRESSED = [["br", ".br", () => zlib.createBrotliDecompress()], ["gzip", ".gz", () => zlib.createGunzip()]];

function validator(stat) {
  // Size and mtime collide after a copy that restores both (rsync -t, docker
  // COPY); the inode makes a false 304 far less likely.
  return `"${stat.size.toString(16)}-${Math.floor(stat.mtimeMs).toString(16)}-${stat.ino.toString(16)}"`;
}

function acceptedCodings(header) {
  const codings = new Set();
  for (const part of String(header || "").toLowerCase().split(",")) {
    const [coding, ...parameters] = part.trim().split(";").map((value) => value.trim());
    const quality = parameters.find((value) => value.startsWith("q="));
    if (coding && !(quality && Number(quality.slice(2)) === 0)) codings.add(coding);
  }
  return codings;
}

async function digest(...streams) {
  const hash = crypto.createHash("sha256");
  await pipeline(...streams, new Writable({ write(chunk, encoding, done) { hash.update(chunk); done(); } }));
  return hash.digest("hex");
}


export function createStaticHandler({ publicDir, dataDir }) {
  const root = fs.realpathSync(publicDir);
  const privateRoot = fs.realpathSync(dataDir);
  function allowed(target) {
    if (!inside(root, target) || inside(privateRoot, target)) return false;
    const relative = path.relative(root, target);
    const parts = relative.split(path.sep);
    if (parts.some(part => part.startsWith("."))) return false;
    if (PRIVATE_ASSET_EXTENSIONS.has(path.extname(target).toLowerCase())) return false;
    return ENTRIES.has(relative) || ["assets", "src"].includes(parts[0]);
  }
  const checked = new Map();
  function precompressed(target, stat, acceptEncoding) {
    const accepted = acceptedCodings(acceptEncoding);
    for (const [coding, suffix, decompress] of PRECOMPRESSED) {
      if (!accepted.has(coding)) continue;
      let file, info;
      try {
        file = fs.realpathSync(target + suffix);
        info = fs.statSync(file);
      } catch { continue; }
      if (!allowed(file) || !info.isFile()) continue;
      const key = `${validator(stat)}|${validator(info)}`;
      const state = checked.get(file);
      if (state?.key === key) {
        if (state.ok === true) return { coding, file, stat: info };
        continue;
      }
      // Serve the plain file until the check, which reads both, is done.
      const entry = { key, ok: "pending" };
      checked.set(file, entry);
      Promise.all([digest(fs.createReadStream(target)), digest(fs.createReadStream(file), decompress())])
        .then(([plain, decoded]) => { entry.ok = plain === decoded; }, () => { entry.ok = false; });
    }
    return null;
  }
  return function serveStatic(req, res, pathname, search = "") {
    // Browsers, crawlers and link previews ask for /favicon.ico whatever the
    // page declares; answer with the brand icon instead of a 404.
    if (pathname === "/favicon.ico") pathname = "/assets/brand/icons/favicon.ico";
    // Errors are never stored: a proxy that caches a stale 404 breaks a module
    // added by the next deployment.
    const notFound = () => res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" }).end("Not found");
    let target;
    let stat;
    try {
      const decoded = decodeURIComponent(pathname);
      if (decoded.includes("\0") || decoded.includes("\\")) return notFound();
      target = path.resolve(root, `.${decoded}`);
      if (!inside(root, target)) return notFound();
      if (fs.statSync(target).isDirectory()) {
        // A directory served without its trailing slash breaks every relative
        // URL in its index.html; send the browser to the canonical URL first,
        // but only when that URL would actually serve something: otherwise the
        // redirect itself confirms that a private directory exists.
        if (!decoded.endsWith("/")) {
          const index = path.join(target, "index.html");
          if (!allowed(index) || !fs.existsSync(index)) return notFound();
          // Relative, like the /index.html redirect: a proxy prefix must survive.
          res.writeHead(301, { Location: `./${pathname.slice(pathname.lastIndexOf("/") + 1)}/${search}`, "Cache-Control": "no-store" }).end();
          return;
        }
        target = path.join(target, "index.html");
      } else if (decoded.endsWith("/")) {
        // A file is not a directory: `/index.html/` must not become a second
        // valid URL for the same resource.
        return notFound();
      }
      target = fs.realpathSync(target);
      if (!allowed(target)) return notFound();
      stat = fs.statSync(target);
      if (!stat.isFile()) return notFound();
    } catch { return notFound(); }

    const ext = path.extname(target).toLowerCase();
    const relative = path.relative(root, target);
    const host = String(req.headers.host || "").replace(/:\d+$/, "").toLowerCase();
    // From here on, everything describes the representation actually sent.
    const encoded = ext === ".glb" ? precompressed(target, stat, req.headers["accept-encoding"]) : null;
    const file = encoded?.file || target;
    const info = encoded?.stat || stat;
    const vary = ext === ".glb" ? { Vary: "Accept-Encoding" } : {};
    // Without a validator, `no-cache` forces a full re-download of the 3D
    // viewer and the catalogues on every page load.
    const etag = validator(info);
    const cacheControl = CACHEABLE_IMAGES.has(ext) || CACHEABLE_STATIC.has(ext) ? "public, max-age=3600" : "no-cache";
    const lastModified = info.mtime.toUTCString();
    const ifNoneMatch = String(req.headers["if-none-match"] || "").trim();
    // RFC 9110: If-None-Match wins when both validators are present, and `*`
    // matches any existing representation.
    const freshByTag = ifNoneMatch
      ? ifNoneMatch.split(",").map((value) => value.trim()).some((value) => value === "*" || value === etag || value === `W/${etag}`)
      : false;
    const since = Date.parse(String(req.headers["if-modified-since"] || ""));
    const freshByDate = !ifNoneMatch && Number.isFinite(since) && Math.floor(info.mtimeMs / 1000) * 1000 <= since;
    if (freshByTag || freshByDate) {
      res.writeHead(304, { ETag: etag, "Cache-Control": cacheControl, "Last-Modified": lastModified, ...vary }).end();
      return;
    }
    // A 190 MB catalogue is fetched once and resumed on a flaky network; without
    // Range a dropped connection restarted from the first byte.
    const range = parseRange(req.headers.range, info.size, req.headers["if-range"], etag, lastModified);
    if (range === "invalid") {
      res.writeHead(416, {
        "Content-Range": `bytes */${info.size}`,
        "Accept-Ranges": "bytes",
        "Content-Type": "text/plain; charset=utf-8",
        "Cache-Control": "no-store",
        ...vary
      }).end("Range not satisfiable");
      return;
    }
    const headers = {
      "Content-Type": MIME[ext] || "application/octet-stream",
      "Content-Length": range ? range.end - range.start + 1 : info.size,
      "Accept-Ranges": "bytes",
      "X-Content-Type-Options": "nosniff",
      "Cache-Control": cacheControl,
      ETag: etag,
      "Last-Modified": lastModified,
      ...vary
    };
    if (encoded) headers["Content-Encoding"] = encoded.coding;
    if (range) headers["Content-Range"] = `bytes ${range.start}-${range.end}/${info.size}`;
    if (ext === ".html") {
      const canonical = CANONICAL_PAGES.get(relative);
      if (canonical) headers.Link = `<${canonical}>; rel="canonical"`;
      // Only canonical public pages on the canonical hosts may be indexed;
      // workshops, prototypes and relay hosts are noindex.
      if (!canonical || !CANONICAL_HOSTS.has(host)) headers["X-Robots-Tag"] = "noindex";
      headers["Content-Security-Policy"] = pagePolicy(target, relative, etag);
    }
    res.writeHead(range ? 206 : 200, headers);
    if (req.method === "HEAD") return res.end();
    // Large catalogues must not block sign-in and state requests while reading.
    const stream = fs.createReadStream(file, range ? { start: range.start, end: range.end } : {});
    stream.on("error", error => res.destroy(error));
    res.on("close", () => stream.destroy());
    stream.pipe(res);
  };
}
