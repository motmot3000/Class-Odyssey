import { getShopItem, getShopItems } from './domain.mjs';

export const CATEGORIES = [
  { type: 'outfit', field: 'skin', label: 'Outfits' },
  { type: 'hat', field: 'hat', label: 'Hats' },
  { type: 'hair', field: 'hair', label: 'Hair Cut' },
  { type: 'hairColor', field: 'hairColor', label: 'Hair Color' },
  { type: 'eyeColor', field: 'eyeColor', label: 'Eye Color' },
  { type: 'accessory', field: 'accessory', label: 'Accessories' },
  { type: 'weapon', field: 'weapon', label: 'Weapons' },
  { type: 'shield', field: 'shield', label: 'Shields' },
  { type: 'shoes', field: 'shoes', label: 'Shoes' },
  { type: 'pet', field: 'pet', label: 'Pets' }
];
export const DEFAULT_LOOK = { persona: 'male', skin: 'vocab-ranger', hat: 'no-hat', weapon: 'no-weapon', shield: 'no-shield', shoes: 'classic-shoes', hair: 'short', hairColor: 'brown-hair', eyeColor: 'brown-eyes', accessory: 'explorer-cap', pet: 'no-pet', tone: 'medium' };
/* These accessories bring their own ears, which replace the default human ears. */
export const EAR_ACCESSORIES = new Set(['elf-ears']);
export const HAIR_PALETTE = { 'brown-hair': '#594432', 'blond-hair': '#CBA75B', 'black-hair': '#252630', 'white-hair': '#E4DFD5', 'red-hair': '#A34A37', 'green-hair': '#4D785C', 'blue-hair': '#447CB0' };
export const EYE_PALETTE = { 'brown-eyes': '#6E4A2E', 'green-eyes': '#2F4C36', 'blue-eyes': '#3B5E86', 'red-eyes': '#7E3A34', 'violet-eyes': '#63497F' };

/* One baked body serves every tone. The viewer multiplies the medium albedo
 * by the target tone so the live 3D matches the vector palette in avatar.mjs.
 * Values are the rendered skin base colours, not the raw delivery maps. */
export const SKIN_TONE_COLORS = {
  light: 0xf0c9a4, medium: 0xdfae7e, tan: 0xc68a55, brown: 0x9a6440, dark: 0x6b452f
};
export const SKIN_TONE_NEUTRAL = 'medium';
/* Browser assets follow the page deployment path. This also supports the
 * bundled workshop without escaping a production sub-path such as /classodyssey/. */
export function resolveAssetBase(pageBase = typeof document === 'undefined' ? null : document.baseURI) {
  return pageBase ? new URL('./assets/', pageBase) : new URL('../assets/', import.meta.url);
}
const ASSET_BASE = resolveAssetBase();
export const CATALOGUE_REVISION = 'catalogue-v22-outfits';
export const CATALOGUE_URL = new URL(`items-3d/catalogue.glb?v=${CATALOGUE_REVISION}`, ASSET_BASE).href;

/* Live base characters used by the game and by the 3D workshop. These are the
 * delivered, stylized reference models (isolated stylized build): natural faces,
 * delivered silhouettes and their own painted materials. The older baked
 * production catalogue (CATALOGUE_URL) stays only for the pipeline tests. */
export const BASE_CATALOGUE_REVISION = 'stylized-v19';
export const BASE_CATALOGUE_URL = new URL(`character-stylized/catalogue.glb?v=${BASE_CATALOGUE_REVISION}`, ASSET_BASE).href;
/* What the browser downloads: the same catalogue merged, quantized and
 * meshopt-compressed by `npm run build:runtime-catalogue`. The Blender
 * export above stays the source for tools and tests. */
export const RUNTIME_CATALOGUE_URL = new URL(`character-stylized/catalogue.runtime.glb?v=${BASE_CATALOGUE_REVISION}`, ASSET_BASE).href;
// Companions are a separate lightweight catalogue shared by both personas.
export const PETS_REVISION = 'pets-v17';
export const PETS_CATALOGUE_URL = new URL(`pets/catalogue.glb?v=${PETS_REVISION}`, ASSET_BASE).href;
export const VIEWER_REVISION = `${BASE_CATALOGUE_REVISION}-${PETS_REVISION}`;
/* The workshop's loading poster must show the delivered base, not the older
 * baked Blender preview, and must carry the revision so a refresh never shows
 * a character cached from an earlier build. */
export const BASE_PREVIEW_URL = new URL(`character-stylized/preview.png?v=${BASE_CATALOGUE_REVISION}`, ASSET_BASE).href;

/* Baked fallback portraits must match the live base, otherwise the old base
 * flashes on the cards before the live portrait replaces it. */
export const PORTRAIT_REVISION = `${BASE_CATALOGUE_REVISION}-front-hd`;

export function pupilLook(pupil, draft = null) {
  const value = (field, fallback) => draft?.[field] || pupil[field] || fallback;
  return {
    persona: pupil.gender === 'girl' ? 'female' : 'male',
    skin: value('skin', 'starter'), hat: value('hat', 'no-hat'),
    weapon: value('weapon', 'no-weapon'), shield: value('shield', 'no-shield'), shoes: value('shoes', 'classic-shoes'), hair: value('hair', pupil.gender === 'girl' ? 'long' : 'short'),
    hairColor: value('hairColor', 'brown-hair'), eyeColor: value('eyeColor', 'brown-eyes'),
    accessory: value('accessory', 'no-accessory'),
    pet: value('pet', 'no-pet'),
    // Same default as normalizePupil in domain.mjs; medium is only the tint reference.
    tone: value('skinTone', 'light')
  };
}
export const PRESETS = {
  ranger: { skin: 'vocab-ranger', hat: 'no-hat', accessory: 'explorer-cap' },
  mage: { skin: 'grammar-mage', hat: 'wizard-hat' },
  knight: { skin: 'honor-knight', hat: 'steel-helm' }
};
const COVERED_HATS = new Set(['feather-beret', 'wizard-hat', 'classy-hat', 'santa-hat', 'straw-hat']);
const OPEN_CROWNS = new Set(['gold-crown']);

const heldItem = (id) => Boolean(id) && !['no-weapon', 'no-shield'].includes(id) && Boolean(getShopItem(id));
// Right forearm per held weapon (tools/blender/arm_pose.py POSES): blades and
// wands are held ready, forearm halfway up; a staff or lantern holds the
// forearm nearly level so the item stands or hangs plumb.
const STAFF_WEAPONS = new Set(['wooden-staff', 'lore-lantern', 'knight-spear', 'hunting-bow', 'spell-grimoire']);
export const armPose = (look) => (look.preview || !heldItem(look.weapon)) ? 'straight'
  : STAFF_WEAPONS.has(look.weapon) ? 'staff' : 'ready';
/* What a weapon carries on the back (the bow's quiver) ships twice: snug on a
 * plain tunic, or out over any cape, hood or mantle. Shop previews use the
 * snug one. */
const SNUG_BACKS = new Set(['starter', 'bard', 'soccer-kit', 'scholar', 'pirate', 'tuxedo']);
export const backFit = (look) => (look.preview || SNUG_BACKS.has(look.skin)) ? 'close' : 'cape';

export function coversLegs(outfitId) {
  return Boolean(getShopItem(outfitId)?.coversLegs);
}

export function visiblePart(data, look, itemsOnly = false) {
  if (data.fit_persona && data.fit_persona !== look.persona) return false;
  // The weapon arm ships hanging and once per bend: the held weapon picks
  // its bend (previews show the hanging arm).
  if (data.arm_pose && data.arm_pose !== armPose(look)) return false;
  if (data.back_fit && data.back_fit !== backFit(look)) return false;
  const slot = data.shop_slot;
  if (!slot) return true;
  if (look.preview) {
    if (slot !== look.preview.slot || data.shop_id !== look.preview.id) return false;
    if (slot === 'hair' && data.ear_fit && data.ear_fit !== 'human') return false;
    return slot !== 'hair' || !data.hat_fit || data.hat_fit === 'open';
  }
  /* Full outfits (Mage, Warrior, Black Mage, Knight, Soccer Kit...) bring their
   * own legs, so the delivered trousers are hidden; shoes swap via the shoes slot. */
  if (slot === 'core') return !itemsOnly && !(data.core_part === 'trousers' && coversLegs(look.skin));
  if (slot === 'persona') {
    if (data.part === 'ears' && EAR_ACCESSORIES.has(look.accessory)) return false;
    // A hand holding an item closes into a fist: open hand and fist swap.
    if (data.part === 'hand' || data.part === 'fist') {
      const holding = data.hand_side === 'left' ? heldItem(look.shield) : heldItem(look.weapon);
      if ((data.part === 'fist') !== holding) return false;
    }
    return !itemsOnly && data.shop_id === look.persona;
  }
  const category = CATEGORIES.find((entry) => entry.type === slot);
  if (!category || look[category.field] !== data.shop_id) return false;
  // Eyewear fits under every hat, except the goggles: the helmet's brow band
  // takes their forehead seat.
  if (slot === 'accessory' && data.shop_id === 'explorer-cap' && look.hat === 'steel-helm') return false;
  if (slot === 'hair') {
    if (look.hat === 'steel-helm') return false;
    const fit = COVERED_HATS.has(look.hat) ? 'covered' : OPEN_CROWNS.has(look.hat) ? 'crowned' : 'open';
    if (data.hat_fit && data.hat_fit !== fit) return false;
    // Locks near the ear exist once per ear shape: cleared around the elf
    // ears, or around the default human ears.
    if (data.ear_fit && data.ear_fit !== (look.accessory === 'elf-ears' ? 'elf' : 'human')) return false;
  }
  return true;
}

export function lookFromParams(params) {
  const look = { ...DEFAULT_LOOK };
  if (['male', 'female'].includes(params.get('persona'))) look.persona = params.get('persona');
  for (const category of CATEGORIES) {
    const value = params.get(category.field);
    if (getShopItem(value)?.type === category.type) look[category.field] = value;
  }
  if (getShopItem(params.get('tone'))?.type === 'tone') look.tone = params.get('tone');
  return look;
}

export function lookSummary(look) {
  return CATEGORIES.slice(0, 3).map(({ field }) => getShopItem(look[field])?.name).join(' · ');
}

export function modeledItemIds() {
  return CATEGORIES.filter(({ type }) => !['hairColor', 'eyeColor'].includes(type)).flatMap(({ type }) => getShopItems(type).filter(({ id }) => !['no-hat', 'no-weapon', 'no-shield', 'bald', 'no-accessory', 'no-pet'].includes(id)).map(({ id }) => id));
}
