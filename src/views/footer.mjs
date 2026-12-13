/* Discreet application footer: copyright, legal links and the studio signature.
 * The year is computed at render time so it stays correct without maintenance.
 * app.mjs reveals the cookie button only after the consent manager has loaded.
 */

import { t } from "../i18n.mjs";

const STUDIO = { name: "Le Cagibi", url: "https://lecagibi.ch", logo: "./assets/lecagibi-logo.png" };

export function renderAppFooter({ signedIn = false } = {}) {
  const year = new Date().getFullYear();
  return `
    <footer class="app-footer">
      <p class="app-footer-copy">© ${year} · ${t("footer.rights")}</p>
      <nav class="app-footer-links" aria-label="${t("footer.legal")}">
        <a href="#mentions-legales">${t("footer.mentions")}</a>
        <span class="app-footer-dot" aria-hidden="true">·</span>
        <a href="#conditions-utilisation">${t("footer.terms")}</a>
        <span class="app-footer-dot" aria-hidden="true">·</span>
        <a href="#politique-de-confidentialite">${t("footer.privacy")}</a>
        <span class="app-footer-dot" aria-hidden="true">·</span>
        <button type="button" class="app-footer-action" data-action="open-coffee">${t("beta.coffee")}</button>
        ${signedIn ? `<span class="app-footer-dot" aria-hidden="true">·</span><button type="button" class="app-footer-action" data-action="open-bug-report">${t("beta.report")}</button>` : ""}
        <span class="app-footer-dot" data-cookies-dot hidden>·</span>
        <button type="button" class="app-footer-cookie" data-action="manage-cookies" data-cookies-button hidden>${t("footer.cookies")}</button>
      </nav>
      <p class="app-footer-made">
        <a class="app-footer-made-by" href="${STUDIO.url}" target="_blank" rel="noopener noreferrer">
          <span>${t("footer.madeBy")}</span>
          <img src="${STUDIO.logo}" alt="${STUDIO.name}" width="306" height="92" loading="lazy" />
        </a>
      </p>
    </footer>`;
}
