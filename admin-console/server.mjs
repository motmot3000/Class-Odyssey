/* Local operator proxy. The backend key stays on this server, not in the
 * browser. Anyone able to reach this listener can perform admin operations.
 */
import http from "node:http";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const assets = new Map([
  ["/", ["index.html", "text/html; charset=utf-8"]],
  ["/console.css", ["console.css", "text/css; charset=utf-8"]],
  ["/console.js", ["console.js", "application/javascript; charset=utf-8"]],
  ["/favicon.svg", ["../assets/brand/icons/favicon-dark.svg", "image/svg+xml"]],
  ["/brand-logo.svg", ["../assets/brand/svg/class-odyssey-horizontal-dark.svg", "image/svg+xml"]]
]);
const API_PATH = /^\/api\/(?:overview|audit|support(?:\/[0-9a-f]{16})?|accounts\/[0-9a-f]{24}(?:\/sessions)?)$/;
const NO_STORE = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow" };

function json(res, status, body) {
  res.writeHead(status, { ...NO_STORE, "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(body));
}

function parseList(value) {
  return String(value || "").split(",").map((item) => item.trim()).filter(Boolean);
}

function inCidr(ip, cidr) {
  if (!cidr) return true;
  const [network, bits] = cidr.split("/");
  const family = net.isIP(network);
  if (!family || net.isIP(ip) !== family || !/^\d+$/.test(bits ?? "") || Number(bits) > (family === 4 ? 32 : 128)) return false;
  const subnet = new net.BlockList();
  subnet.addSubnet(network, Number(bits), family === 4 ? "ipv4" : "ipv6");
  return subnet.check(ip, family === 4 ? "ipv4" : "ipv6");
}

async function readBody(req) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 4096) {
      const error = new Error("payload too large");
      error.status = 413;
      throw error;
    }
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString("utf8");
}

export function createConsoleServer({
  apiUrl = process.env.CONSOLE_API_URL || "http://127.0.0.1:5180",
  key = process.env.ADMIN_CONSOLE_KEY,
  host = process.env.CONSOLE_HOST || "127.0.0.1",
  allowedCidr = process.env.CONSOLE_ALLOWED_CIDR || "",
  allowedHosts = process.env.CONSOLE_ALLOWED_HOSTS || "",
  fetchImpl = fetch
} = {}) {
  if (!key || key.length < 32) throw new Error("ADMIN_CONSOLE_KEY must contain at least 32 characters");
  const upstream = new URL(apiUrl);
  if (upstream.username || upstream.password || upstream.search || upstream.hash || (upstream.protocol !== "https:" && !(upstream.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]"].includes(upstream.hostname)))) {
    throw new Error("CONSOLE_API_URL must be an HTTPS URL (HTTP is only allowed for loopback testing)");
  }
  const cidrs = parseList(allowedCidr);
  if (cidrs.some((cidr) => !inCidr(cidr.split("/")[0], cidr))) throw new Error("CONSOLE_ALLOWED_CIDR must be a comma-separated list of valid IPv4 or IPv6 CIDRs");
  const extraHosts = parseList(allowedHosts).map((name) => name.toLowerCase());
  if (extraHosts.some((name) => !/^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$/.test(name))) throw new Error("CONSOLE_ALLOWED_HOSTS must be a comma-separated list of host names");

  // An IPv6 literal arrives in the Host header between brackets.
  const hostName = (address) => (net.isIP(address) === 6 ? `[${address.toLowerCase()}]` : address);
  const hosts = new Set(["localhost", "127.0.0.1", "[::1]", hostName(host), ...extraHosts]);
  if (host === "0.0.0.0" || host === "::") {
    for (const addresses of Object.values(os.networkInterfaces())) {
      for (const address of addresses || []) if (address.family === "IPv4" || host === "::") hosts.add(hostName(address.address));
    }
  }
  return http.createServer(async (req, res) => {
    const requestHost = String(req.headers.host || "");
    const hostname = requestHost.replace(/:\d+$/, "").toLowerCase();
    const ip = String(req.socket.remoteAddress || "").replace(/^::ffff:/, "");
    const clientAllowed = ip.startsWith("127.") || ip === "::1" || !cidrs.length || cidrs.some((cidr) => inCidr(ip, cidr));
    if (!hosts.has(hostname) || !net.isIP(ip) || !clientAllowed) return json(res, 403, { error: "Accès réseau refusé" });
    let pathname;
    try {
      pathname = new URL(req.url, "http://localhost").pathname;
    } catch {
      return json(res, 400, { error: "Requête invalide" });
    }
    if (assets.has(pathname) && req.method === "GET") {
      const [name, type] = assets.get(pathname);
      let content;
      try {
        content = fs.readFileSync(path.join(root, name));
      } catch {
        // A missing local asset must not take the whole console down.
        return json(res, 500, { error: "Ressource locale introuvable" });
      }
      res.writeHead(200, { ...NO_STORE, "Content-Type": type, "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'" });
      return res.end(content);
    }
    if (!API_PATH.test(pathname)) return json(res, 404, { error: "Introuvable" });
    const allowedMethod = ["/api/overview", "/api/audit", "/api/support"].includes(pathname) ? ["GET"] : pathname.startsWith("/api/support/") ? ["PATCH"] : pathname.endsWith("/sessions") ? ["DELETE"] : ["PATCH", "DELETE"];
    if (!allowedMethod.includes(req.method)) return json(res, 405, { error: "Méthode non autorisée" });
    // Behind Caddy or tailscale serve the page is HTTPS while this process speaks
    // plain HTTP: trust the proxy-declared scheme, default to http.
    const scheme = String(req.headers["x-forwarded-proto"] || "http").split(",")[0].trim().toLowerCase() === "https" ? "https" : "http";
    if (req.method !== "GET" && (req.headers.origin !== `${scheme}://${requestHost}` || (!pathname.endsWith("/sessions") && !String(req.headers["content-type"] || "").startsWith("application/json")))) {
      return json(res, 403, { error: "Origine de la requête refusée" });
    }
    const remotePath = `/api/console${pathname.slice(4)}`;
    try {
      const body = req.method === "PATCH" || (req.method === "DELETE" && !pathname.endsWith("/sessions")) ? await readBody(req) : undefined;
      const target = new URL(`${upstream.pathname.replace(/\/$/, "")}${remotePath}`, upstream.origin);
      const response = await fetchImpl(target, {
        method: req.method,
        headers: { "X-Console-Key": key, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
        body,
        redirect: "error",
        signal: AbortSignal.timeout(12000)
      });
      const text = await response.text();
      if (!response.headers.get("content-type")?.includes("application/json")) return json(res, 502, { error: "Le backend a répondu dans un format inattendu. Vérifier son déploiement et l’URL configurée." });
      res.writeHead(response.status, { ...NO_STORE, "Content-Type": "application/json; charset=utf-8" });
      return res.end(text);
    } catch (error) {
      // A body the console refused is not an upstream outage: say so, or the
      // operator chases a network problem that does not exist.
      if (error.status) return json(res, error.status, { error: "Requête trop volumineuse" });
      console.error("Console upstream unavailable:", error.message);
      return json(res, 502, { error: "Connexion au backend impossible. Vérifier l’URL et la connexion réseau." });
    }
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const host = process.env.CONSOLE_HOST || "127.0.0.1";
  const port = Number(process.env.CONSOLE_PORT || 5191);
  createConsoleServer({ host }).listen(port, host, () => console.log(`Console Class Odyssey : http://${host}:${port}`));
}
