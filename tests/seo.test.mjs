import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { createGameServer } from "../server/server.mjs";
import { getLang, setLang } from "../src/i18n.mjs";

/* On-page SEO is a contract, not a one-off cleanup: every public page keeps its
 * title, description, canonical, language pairs, structured data and links in
 * step with the sitemap. A page added to the sitemap is checked automatically. */

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const ORIGIN = "https://classodyssey.com";

const APP_HASHES = new Set(["mentions-legales", "politique-de-confidentialite", "conditions-utilisation", "tarteaucitron"]);

const read = (file) => fs.readFileSync(path.join(ROOT, file), "utf8");
const entities = { "&nbsp;": " ", "&amp;": "&", "&quot;": '"', "&#39;": "'", "&lt;": "<", "&gt;": ">" };
const decode = (text) => text.replace(/&(?:nbsp|amp|quot|lt|gt|#39);/g, (entity) => entities[entity]);
const normalize = (text) => decode(text).replace(/<[^>]+>/g, " ").replace(/[’‘]/g, "'").replace(/\s+/g, " ").trim();
const attr = (html, selector) => selector.exec(html)?.[1];

function sitemapUrls() {
  const xml = read("sitemap.xml");
  return [...xml.matchAll(/<url>([\s\S]*?)<\/url>/g)].map(([, block]) => ({
    loc: attr(block, /<loc>([^<]+)<\/loc>/),
    lastmod: attr(block, /<lastmod>([^<]+)<\/lastmod>/),
    alternates: [...block.matchAll(/<xhtml:link rel="alternate" hreflang="([^"]+)" href="([^"]+)"\/>/g)].map(([, lang, href]) => [lang, href])
  }));
}

const fileOf = (loc) => (loc === `${ORIGIN}/` ? "index.html" : loc.slice(ORIGIN.length + 1));
const pages = () => sitemapUrls().map((entry) => ({ ...entry, file: fileOf(entry.loc), html: read(fileOf(entry.loc)) }));

async function serve() {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), "class-odyssey-seo-"));
  const server = createGameServer({ dataDir, publicDir: ROOT, founderUsername: "founder.test", founderPassword: "founder-secret" });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  return {
    base: `http://127.0.0.1:${server.address().port}`,
    async close() {
      server.closeAllConnections?.();
      await new Promise((resolve) => server.close(resolve));
      fs.rmSync(dataDir, { recursive: true, force: true });
    }
  };
}

test("the sitemap lists the pages visitors can find, and each one is served as indexable", async () => {
  const entries = pages();
  assert.ok(entries.length >= 6, "home, both gamification dossiers and the guides");
  assert.equal(new Set(entries.map((entry) => entry.loc)).size, entries.length, "no duplicated URL");
  const app = await serve();
  try {
    for (const { loc, file, lastmod } of entries) {
      assert.match(lastmod, /^\d{4}-\d{2}-\d{2}$/, loc);
      assert.ok(Date.parse(lastmod) <= Date.now() + 86_400_000, `${loc}: lastmod is in the future`);
      const response = await fetch(app.base + (loc === `${ORIGIN}/` ? "/" : `/${file}`));
      await response.arrayBuffer();
      assert.equal(response.status, 200, loc);
      assert.equal(response.headers.get("x-robots-tag"), null, `${loc} must be indexable`);
      assert.equal(response.headers.get("link"), `<${loc}>; rel="canonical"`, loc);
    }
    for (const route of ["/robots.txt", "/sitemap.xml", "/llms.txt", "/favicon.ico"]) {
      const response = await fetch(app.base + route);
      await response.arrayBuffer();
      assert.equal(response.status, 200, route);
    }
  } finally { await app.close(); }
});

test("every public page carries its on-page essentials", () => {
  const titles = new Set();
  const descriptions = new Set();
  for (const { loc, file, html } of pages()) {
    const title = normalize(attr(html, /<title>([^<]+)<\/title>/) ?? "");
    assert.ok(title.length >= 25 && title.length <= 70, `${file}: title is ${title.length} characters`);
    assert.ok(!titles.has(title), `${file}: duplicated title`);
    titles.add(title);

    const description = normalize(attr(html, /<meta name="description" content="([^"]*)"/) ?? "");
    assert.ok(description.length >= 100 && description.length <= 160, `${file}: description is ${description.length} characters`);
    assert.ok(!descriptions.has(description), `${file}: duplicated description`);
    descriptions.add(description);

    assert.equal(attr(html, /<link rel="canonical" href="([^"]+)"/), loc, `${file}: canonical`);
    assert.match(html, /<html lang="(?:fr|en)"/, `${file}: lang`);
    assert.doesNotMatch(html, /<meta name="robots" content="[^"]*noindex/i, `${file}: noindex`);
    assert.match(html, /<meta name="viewport" /, `${file}: viewport`);
    assert.equal((html.match(/<h1\b/g) || []).length, 1, `${file}: exactly one h1 in the served HTML`);

    assert.equal(attr(html, /<meta property="og:url" content="([^"]+)"/), loc, `${file}: og:url`);
    assert.ok(attr(html, /<meta property="og:title" content="([^"]+)"/), `${file}: og:title`);
    assert.ok(attr(html, /<meta property="og:description" content="([^"]+)"/), `${file}: og:description`);
    assert.equal(attr(html, /<meta name="twitter:card" content="([^"]+)"/), "summary_large_image", `${file}: twitter:card`);
    const image = attr(html, /<meta property="og:image" content="([^"]+)"/);
    assert.ok(image?.startsWith(`${ORIGIN}/`), `${file}: og:image`);
    assert.ok(fs.existsSync(path.join(ROOT, image.slice(ORIGIN.length + 1))), `${file}: ${image} does not exist`);

    for (const [tag] of html.matchAll(/<img\b[^>]*>/g)) assert.match(tag, /\salt="/, `${file}: image without alt text: ${tag.slice(0, 80)}`);
  }
});

test("language alternatives are reciprocal and match the sitemap", () => {
  const entries = pages();
  const declared = new Map();
  for (const { loc, html } of entries) {
    const links = [...html.matchAll(/<link rel="alternate" hreflang="([^"]+)" href="([^"]+)"/g)].map(([, lang, href]) => [lang, href]);
    if (links.length) declared.set(loc, links);
  }
  assert.ok(declared.size >= 2, "the French and English dossiers declare their alternates");
  for (const { loc, alternates } of entries) {
    assert.deepEqual(alternates, declared.get(loc) ?? [], `${loc}: sitemap and page disagree on hreflang`);
  }
  for (const [loc, links] of declared) {
    assert.ok(links.some(([lang, href]) => href === loc && lang !== "x-default"), `${loc}: must reference itself`);
    for (const [, href] of links) assert.deepEqual(declared.get(href)?.slice().sort(), links.slice().sort(), `${loc} → ${href} is not reciprocal`);
  }
});

test("internal links and anchors resolve", () => {
  const entries = pages();
  const ids = new Map(entries.map(({ file, html }) => [file, new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(([, id]) => id))]));
  for (const { file, html } of entries) {
    for (const [, href] of html.matchAll(/<a\b[^>]*\shref="([^"]+)"/g)) {
      if (/^(?:https?:|mailto:)/.test(href)) continue;
      const [target, fragment] = href.split("#");
      if (fragment === undefined && target === "") continue;
      if (target === "./" || target === "") {
        // The app's own routes (#mentions-legales…) and the consent panel are
        // not static ids: only the home page, which hosts the app, may use them.
        const consent = fragment === "tarteaucitron" && html.includes("tarteaucitron.js");
        if (target === "" && fragment) assert.ok(ids.get(file).has(fragment) || consent || (file === "index.html" && APP_HASHES.has(fragment)), `${file}: #${fragment} not found`);
        continue;
      }
      const targetFile = target.replace(/^\.\//, "");
      assert.ok(fs.existsSync(path.join(ROOT, targetFile)), `${file}: ${href} points to a missing file`);
      if (fragment && ids.has(targetFile)) assert.ok(ids.get(targetFile).has(fragment), `${file}: ${href} points to a missing anchor`);
    }
  }
});

test("structured data parses, stays truthful and matches the visible page", () => {
  for (const { loc, file, html, lastmod } of pages()) {
    const blocks = [...html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)].map(([, json]) => JSON.parse(json));
    assert.ok(blocks.length >= 1, `${file}: structured data`);
    const nodes = blocks.flatMap((block) => block["@graph"] ?? [block]);
    const types = nodes.flatMap((node) => [node["@type"]].flat());
    if (file === "index.html") {
      for (const type of ["Organization", "WebSite", "WebApplication"]) assert.ok(types.includes(type), `${file}: ${type}`);
    } else {
      const article = nodes.find((node) => [node["@type"]].flat().includes("Article"));
      assert.ok(article, `${file}: Article`);
      assert.equal(article.url, loc, `${file}: Article url`);
      assert.ok(article.headline && article.author?.name && article.publisher?.logo?.url, `${file}: Article essentials`);
      assert.match(article.datePublished, /^\d{4}-\d{2}-\d{2}$/);
      assert.ok(article.dateModified >= article.datePublished, `${file}: dateModified before datePublished`);
      assert.equal(article.dateModified, lastmod, `${file}: dateModified and sitemap lastmod differ`);
      assert.ok(types.includes("BreadcrumbList"), `${file}: BreadcrumbList`);
    }
    // FAQ markup only describes questions the page actually shows.
    const faq = nodes.find((node) => node["@type"] === "FAQPage");
    if (faq) {
      const visible = new Set([...html.matchAll(/<summary>([\s\S]*?)<\/summary>/g)].map(([, text]) => normalize(text)));
      for (const question of faq.mainEntity) assert.ok(visible.has(normalize(question.name)), `${file}: FAQ question not shown: ${question.name}`);
    }
  }
});

test("the home page metadata is the one the app sets at runtime", () => {
  const html = read("index.html");
  // The sign-in screen rewrites the title and description from i18n; the
  // French copy must agree with the static markup crawlers read first.
  const source = read("src/i18n-extra.mjs");
  const pair = (key) => {
    const match = new RegExp(`"${key}":\\s*\\[\\s*"([^"]+)",\\s*"([^"]+)"`).exec(source);
    assert.ok(match, `${key} is translated in both languages`);
    return match.slice(1, 3);
  };
  const [title] = pair("welcome.seoTitle");
  const [description] = pair("welcome.seoDescription");
  assert.equal(normalize(attr(html, /<title>([^<]+)<\/title>/)), normalize(title));
  assert.equal(normalize(attr(html, /<meta name="description" content="([^"]*)"/)), normalize(description));
  assert.equal(normalize(attr(html, /<meta property="og:title" content="([^"]*)"/)), normalize(title));
  assert.equal(normalize(attr(html, /<meta property="og:description" content="([^"]*)"/)), normalize(description));
});

test("the static presentation on the home page stays bilingual and hidden once signed in", () => {
  const html = read("index.html");
  assert.match(html, /<section class="landing-info" id="presentation" lang="fr"/);
  assert.match(html, /<section class="landing-info" id="presentation-en" lang="en"/);
  const css = read("src/welcome.css");
  assert.match(css, /html\[data-signed-in="true"\] \.landing-info/);
  assert.match(css, /html\[lang="en"\] \.landing-info\[lang="fr"\]/);
  assert.match(css, /html\[lang="fr"\] \.landing-info\[lang="en"\]/);
  // Both languages answer the same questions.
  const faq = (lang) => (new RegExp(`<section class="landing-info" id="presentation${lang === "en" ? "-en" : ""}"[\\s\\S]*?</section>`).exec(html)[0].match(/<details>/g) || []).length;
  assert.equal(faq("fr"), faq("en"));
});

test("the home page opens in French and the switch names English in full, on phones too", () => {
  const html = read("index.html");
  assert.match(html, /<html lang="fr"/);
  assert.match(html, /<span id="current-lang" lang="en">English<\/span>/);
  // No rule may hide the label or squeeze the switch to a bare flag on phones.
  const css = read("src/welcome.css");
  assert.doesNotMatch(css, /#current-lang\s*\{[^}]*display:\s*none/);
  assert.doesNotMatch(css, /#lang-toggle\s*\{[^}]*width:\s*44px/);
  // The label follows the language: it always names the one the switch leads to.
  const label = { textContent: "", lang: "" };
  const keep = Object.getOwnPropertyDescriptor(globalThis, "document");
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    writable: true,
    value: { documentElement: {}, getElementById: (id) => (id === "current-lang" ? label : { setAttribute() {} }) }
  });
  const before = getLang();
  try {
    setLang("fr");
    assert.deepEqual([label.textContent, label.lang], ["English", "en"]);
    setLang("en");
    assert.deepEqual([label.textContent, label.lang], ["Français", "fr"]);
  } finally {
    if (keep) Object.defineProperty(globalThis, "document", keep);
    else delete globalThis.document;
    setLang(before);
  }
});

test("the production image ships every public page and crawler file", () => {
  // A page that is in the sitemap but missing from the image would be a 404
  // for Google. The Dockerfile copies root files by name or by *.html.
  const copied = [...read("Dockerfile").matchAll(/^COPY\s+(.+?)\s+\.\/\s*$/gm)].flatMap(([, list]) => list.split(/\s+/));
  const shipped = (file) => copied.includes(file) || (copied.includes("*.html") && file.endsWith(".html"));
  for (const { file } of pages()) assert.ok(shipped(file), `Dockerfile does not copy ${file}`);
  for (const file of ["robots.txt", "sitemap.xml", "llms.txt"]) assert.ok(shipped(file), `Dockerfile does not copy ${file}`);
});

test("robots.txt keeps rendering resources crawlable and llms.txt lists indexable pages only", () => {
  const robots = read("robots.txt");
  assert.match(robots, /^Sitemap: https:\/\/classodyssey\.com\/sitemap\.xml$/m);
  assert.doesNotMatch(robots, /^Disallow:\s*\/(?:assets|src)\b/m, "crawlers need /assets and /src to render a page");
  assert.doesNotMatch(robots, /^Disallow:\s*\/\s*$/m);
  const known = new Set(sitemapUrls().map((entry) => entry.loc));
  for (const [, url] of read("llms.txt").matchAll(/\]\((https:\/\/classodyssey\.com\/[^)]*)\)/g)) assert.ok(known.has(url), `llms.txt links a page that is not in the sitemap: ${url}`);
});
