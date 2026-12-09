/* Title tag (ribbon, plaque) and backdrop layers, shared by the game and the
 * 3D workshop. The caller passes the displayed name, translated in the game;
 * the styles live in src/titles.css. */

import { getShopItems } from "./domain.mjs";

const escape = (value) => String(value)
  .replaceAll("&", "&amp;")
  .replaceAll("<", "&lt;")
  .replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;")
  .replaceAll("'", "&#039;");

export function titleItem(id) {
  const titles = getShopItems("title");
  return titles.find((item) => item.id === id) || titles[0];
}

/* Tiers by unlock level: Rookie 1, Pupil and Explorer 2, Star and Champion 3,
 * Leader and King 4, Master and Legend 5. */
export function titleTier(item) {
  const level = item?.minLevel || 1;
  if (level >= 12) return 5;
  if (level >= 6) return 4;
  if (level >= 4) return 3;
  if (level >= 2) return 2;
  return 1;
}

/* Decorative layers around the hero. Each title decides in CSS which layers it
 * lights up (aura, orbit, side flourishes, emblems, particles, floor), so early
 * titles stay quiet and later ones accumulate ornament. None of them sits on
 * the character: they frame it from the sides, the floor and above the head. */
export function titleBackdrop() {
  return ["halo", "orbit", "flourish", "emblem", "sparkles", "frame"]
    .map((layer) => `<span class="title-${layer}" aria-hidden="true"></span>`)
    .join("");
}

/* `label` turns the ribbon into a plaque headed by that word. */
export function titleTag(item, name, { label = null } = {}) {
  const tier = titleTier(item);
  const labelled = label !== null;
  const ornament = `<svg class="title-ornament" viewBox="0 0 48 32" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path class="orn-base" d="M2 16h22"/>
    <path class="orn-gem" d="m26 16 4-4 4 4-4 4z"/>
    ${tier >= 2 ? '<path class="orn-leaf" d="M9 16c1-4 4-6 8-6"/><path class="orn-leaf" d="M9 16c1 4 4 6 8 6"/>' : ""}
    ${tier >= 3 ? '<path class="orn-star" d="m14 3 1.7 3.3 3.6.5-2.6 2.5.6 3.6L14 11.3l-3.3 1.6.6-3.6-2.6-2.5 3.6-.5z"/>' : ""}
    ${tier >= 4 ? '<path class="orn-crown" d="M5 11l3-6 4 3.5L16 4l3 7z"/>' : ""}
    ${tier >= 5 ? '<path class="orn-rays" d="M30 2l2 5M37 1l1 5M44 4l-2 4"/><circle class="orn-dot" cx="33" cy="21" r="1.3"/><circle class="orn-dot" cx="39" cy="23" r="1.1"/><circle class="orn-dot" cx="45" cy="19" r="1"/>' : ""}
  </svg>`;
  return `<span class="hero-title-tag title-${escape(item.id)}" data-title-tier="${tier}" data-title-id="${escape(item.id)}" ${labelled ? 'data-title-labelled' : ''}>
    ${labelled ? `<span class="hero-title-label">${escape(label)}</span>` : ''}
    ${labelled && tier >= 2 ? '<span class="title-glyph" aria-hidden="true"></span>' : ''}
    <span class="hero-title-ribbon">${ornament}<span class="hero-title-name">${escape(name)}</span>${ornament}</span>
  </span>`;
}
