import { getShopItems, getShopItem } from './domain.mjs';
import { renderHero } from './avatar.mjs';
import { CATEGORIES, DEFAULT_LOOK, HAIR_PALETTE, EYE_PALETTE, PRESETS, lookFromParams, lookSummary, modeledItemIds, RUNTIME_CATALOGUE_URL, BASE_PREVIEW_URL } from './items-3d-model.mjs';
import { titleItem, titleTier, titleBackdrop, titleTag } from './title-tag.mjs';

const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
let look = lookFromParams(new URLSearchParams(location.search));
// The earned title is no 3D part: it frames the hero (backdrop, ribbon) as in the game.
let title = titleItem(new URLSearchParams(location.search).get('title')).id;
const TABS = [...CATEGORIES, { type: 'title', field: 'title', label: 'Titles' }];
const reviewModel = new URLSearchParams(location.search).get('model');
let category = 'outfit';
let viewer;
let pending = false;
let controlsReady = false;
let rotating = false;
let compare = false;
let inView = true;
let angle = 'quarter';
const viewNames = { front: 'de face', quarter: 'de trois quarts', back: 'de dos', head: 'détail de la tête', item: 'détail de l’objet', free: 'libre' };
const names = { male: 'Noa', female: 'Mila' };

$('#collection-count').textContent = `${modeledItemIds().length} modèles`;
$('#categories').innerHTML = TABS.map(({ type, label }) => `<button type="button" data-category="${type}" aria-pressed="${type === category}">${label}</button>`).join('');

/* The loading poster is set here so it always points at the delivered base and
 * carries the revision: a plain baked URL stayed cached and the old character
 * flashed back on every refresh. */
$('#poster').src = BASE_PREVIEW_URL;
$('#title-backdrop').innerHTML = titleBackdrop();

/* Open the companion app without putting credentials into a public URL.
 * The developer signs in through the same form as any other account. */
const APP_PORT = '5180';
const appUrl = new URL(`${location.protocol}//${location.hostname}:${APP_PORT}/`);
$('#open-app').href = appUrl.href;

function setReady(ready) {
  controlsReady = ready;
  $$('[data-persona], [data-preset], [data-angle], [data-category], #choices button, #rotate, #export, #export-kind, #reset, #compare').forEach(button => { button.disabled = !ready; });
}

function equipped(type) {
  return type === 'title' ? title : look[CATEGORIES.find(entry => entry.type === type).field];
}

function renderChoices() {
  const worn = equipped(category);
  $('#choices').innerHTML = getShopItems(category).map(item => `
    <button class="choice" data-item="${item.id}" type="button" aria-pressed="${worn === item.id}" ${controlsReady ? '' : 'disabled'}>
      ${category === 'hairColor' ? `<span class="swatch" style="--hair-color:${HAIR_PALETTE[item.id]}" aria-hidden="true"></span>` : category === 'eyeColor' ? `<span class="swatch" style="--hair-color:${EYE_PALETTE[item.id]}" aria-hidden="true"></span>` : '<span class="selection-dot" aria-hidden="true"></span>'}
      <span><strong>${item.name}</strong><small>Niveau ${item.minLevel}${worn === item.id ? ' · Équipé' : ''}</small></span>
      <span class="price">${item.price ? `${item.price} pièces` : 'Gratuit'}</span>
    </button>`).join('');
}

function sync() {
  const name = names[look.persona];
  const referenceFile = `${look.persona === 'female' ? 'girl' : 'boy'}-medium.glb`;
  $('#reference-link').href = `/assets/characters-base/${referenceFile}`;
  $('#reference-link').download = referenceFile;
  $('#reference-link').setAttribute('aria-label', `Télécharger la base de référence de ${name} (.glb)`);
  $('#character-name').textContent = name;
  $('#loadout').textContent = lookSummary(look);
  $('#viewer').setAttribute('aria-label', `${name} — ${lookSummary(look)}, vue ${rotating ? 'en rotation' : viewNames[angle]}`);
  $$('[data-persona]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.persona === look.persona)));
  $$('[data-preset]').forEach(button => button.setAttribute('aria-pressed', String(Object.entries(PRESETS[button.dataset.preset]).every(([field, id]) => look[field] === id))));
  const earned = titleItem(title);
  $('#title-backdrop').dataset.titleId = earned.id;
  $('#title-backdrop').dataset.titleTier = titleTier(earned);
  $('#title-tag').innerHTML = titleTag(earned, earned.name);
  $('#equipped-list').innerHTML = TABS.map(({ type, label }) => `<div><dt>${label}</dt><dd>${getShopItem(equipped(type)).name}</dd></div>`).join('');
  $('#svg-reference').innerHTML = renderHero({ id: '3d-reference', name, ...look, skinTone: look.tone, gender: look.persona === 'female' ? 'girl' : 'boy', face: 'smile' });
  const url = new URL(location.href);
  for (const [key, value] of Object.entries(look)) url.searchParams.set(key, value);
  url.searchParams.set('title', title);
  history.replaceState(null, '', url);
  if (viewer) {
    const { pieces, triangles } = viewer.applyLook(look);
    $('#geometry-info').textContent = `${pieces} pièces · ${new Intl.NumberFormat('fr').format(triangles)} triangles`;
  }
  renderChoices();
}

function syncView() {
  $$('[data-angle]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.angle === angle)));
  $('#rotate').setAttribute('aria-pressed', String(rotating));
  $('#compare').setAttribute('aria-pressed', String(compare));
  $('#compare').textContent = compare ? 'Revenir au personnage 3D' : 'Voir la référence 2D';
  $('#viewer').hidden = compare;
  $('#svg-reference').hidden = !compare;
  $('#render-mode').textContent = compare ? 'Référence SVG du jeu' : viewer ? '3D en temps réel' : 'Aperçu Blender';
  viewer?.setActive(inView && !document.hidden && !compare);
  $('#viewer').setAttribute('aria-label', `${names[look.persona]} — ${lookSummary(look)}, vue ${rotating ? 'en rotation' : viewNames[angle]}`);
}

async function load() {
  if (pending || viewer) return;
  pending = true; setReady(false); $('#retry').hidden = true; $('#loading-status').hidden = false;
  $('#loading-status').textContent = 'Préparation du personnage et des équipements…';
  try {
    const { createItemsViewer } = await import('./items-3d-viewer.mjs');
    viewer = await createItemsViewer($('#viewer'), look, {
      // The workshop must mirror the deployed game: it loads the runtime build
      // of the live base characters (character-stylized), never the older
      // baked catalogue. ?model= can still name the Blender export to compare.
      modelURL: reviewModel || RUNTIME_CATALOGUE_URL,
      onProgress: value => { $('#loading-status').textContent = `Chargement des modèles… ${value} %`; },
      onError: text => { setReady(false); $('#loading-status').textContent = text; $('#loading-status').hidden = false; $('#poster').hidden = false; $('#viewer canvas').hidden = true; $('#render-mode').textContent = 'Aperçu Blender'; },
      onRestore: () => { $('#loading-status').hidden = true; $('#poster').hidden = true; $('#viewer canvas').hidden = false; setReady(true); sync(); syncView(); },
      onFreeView: () => { angle = 'free'; rotating = false; syncView(); }
    });
    $('#poster').hidden = true; $('#loading-status').hidden = true; setReady(true); sync(); syncView();
  } catch (error) {
    console.error('Equipment viewer:', error);
    $('#loading-status').textContent = 'La 3D n’a pas pu être chargée. L’aperçu Blender reste disponible.';
    $('#retry').hidden = false; $('#render-mode').textContent = 'Aperçu Blender';
  } finally { pending = false; }
}

$('#categories').addEventListener('click', event => {
  const button = event.target.closest('[data-category]'); if (!button) return;
  category = button.dataset.category;
  $$('[data-category]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
  renderChoices();
});
$('#choices').addEventListener('click', event => {
  const button = event.target.closest('[data-item]'); if (!button || !viewer) return;
  const item = getShopItem(button.dataset.item);
  if (item.type === 'title') title = item.id;
  else look[CATEGORIES.find(entry => entry.type === item.type).field] = item.id;
  $('#action-status').textContent = ''; sync();
  $(`[data-item="${item.id}"]`).focus({ preventScroll: true });
});
$$('[data-persona]').forEach(button => button.addEventListener('click', () => {
  look.persona = button.dataset.persona;
  if (['short', 'long'].includes(look.hair)) look.hair = look.persona === 'female' ? 'long' : 'short';
  sync();
}));
$$('[data-preset]').forEach(button => button.addEventListener('click', () => { look = { ...look, ...PRESETS[button.dataset.preset] }; compare = false; sync(); syncView(); }));
$$('[data-angle]').forEach(button => button.addEventListener('click', () => { angle = button.dataset.angle; rotating = false; compare = false; viewer.setAngle(angle); syncView(); }));
$('#rotate').addEventListener('click', () => { rotating = !rotating; if (rotating) angle = 'free'; compare = false; viewer.setRotation(rotating); syncView(); });
$('#compare').addEventListener('click', () => { compare = !compare; syncView(); });
$('#reset').addEventListener('click', () => { look = { ...DEFAULT_LOOK }; title = titleItem().id; angle = 'quarter'; rotating = false; compare = false; viewer.setAngle(angle); $('#action-status').textContent = ''; sync(); syncView(); });
$('#retry').addEventListener('click', load);
$('#export').addEventListener('click', async () => {
  setReady(false);
  $('#action-status').textContent = 'Préparation du fichier 3D…';
  const onlyItems = $('#export-kind').value === 'items';
  try {
    const data = await viewer.exportLook(onlyItems);
    const url = URL.createObjectURL(new Blob([data], { type: 'model/gltf-binary' }));
    const link = document.createElement('a'); link.href = url;
    link.download = `class-odyssey-${onlyItems ? 'items' : names[look.persona].toLowerCase()}-${look.skin}-${look.weapon}.glb`;
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 30000);
    $('#action-status').textContent = 'La combinaison affichée a été exportée.';
  } catch (error) { console.error('Equipment export:', error); $('#action-status').textContent = 'L’export a échoué. Réessayez.'; }
  finally { setReady(true); }
});
document.addEventListener('visibilitychange', () => viewer?.setActive(inView && !document.hidden && !compare));
new IntersectionObserver(entries => { inView = entries[0].isIntersecting; viewer?.setActive(inView && !document.hidden && !compare); }).observe($('.stage'));
sync(); load();
