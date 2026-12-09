import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import test from 'node:test';
import { createInitialState, getCurrentClass, SHOP_ITEMS } from '../src/domain.mjs';
import { CATALOGUE_REVISION, BASE_CATALOGUE_REVISION, BASE_CATALOGUE_URL, PORTRAIT_REVISION, modeledItemIds, visiblePart, DEFAULT_LOOK, resolveAssetBase } from '../src/items-3d-model.mjs';
import { renderItemThumbnail, renderHeroPortrait } from '../src/equipment-previews.mjs';
import { renderOdysseyStudent, renderOdysseyShop } from '../src/views/odyssey.mjs';

const root = new URL('../assets/items-3d/', import.meta.url);
function catalogue() {
  const data=readFileSync(new URL('catalogue.glb',root));
  const main = JSON.parse(data.subarray(20,20+data.readUInt32LE(12)).toString());
  const pets = readFileSync(new URL('../pets/catalogue.glb', root));
  main.nodes.push(...JSON.parse(pets.subarray(20,20+pets.readUInt32LE(12)).toString()).nodes);
  return main;
}

test('the live base characters are the delivered stylized catalogue', () => {
  assert.equal(BASE_CATALOGUE_REVISION, 'stylized-v19');
  assert.match(BASE_CATALOGUE_URL, /assets\/character-stylized\/catalogue\.glb\?v=stylized-v19$/);
  assert.notEqual(BASE_CATALOGUE_URL, CATALOGUE_REVISION);
  const data = readFileSync(new URL('../assets/character-stylized/catalogue.glb', import.meta.url));
  assert.equal(data.toString('ascii', 0, 4), 'glTF');
  const manifest = JSON.parse(readFileSync(new URL('../assets/character-stylized/manifest.json', import.meta.url)));
  assert.equal(manifest.appearanceRevision, BASE_CATALOGUE_REVISION);
  assert.ok(manifest.parts['persona:male'] > 0 && manifest.parts['persona:female'] > 0);
  assert.ok(manifest.parts['outfit:story-keeper'] > 0);
  assert.ok(manifest.parts['outfit:soccer-kit'] > 0);
  assert.ok(manifest.parts['hair:short'] > 0 && manifest.parts['hair:long'] > 0 && manifest.parts['hair:medium-cut'] > 0 && manifest.parts['hair:curly'] > 0);
  assert.ok(manifest.parts['hair:spiky'] > 0 && manifest.parts['hair:bun'] > 0);
  assert.ok(manifest.parts['hair:ponytail'] > 0, 'ponytail');
  for (const id of ['pigtails', 'long-braid', 'royal-hair']) assert.equal(manifest.parts[`hair:${id}`] || 0, 0, id);
  assert.ok(manifest.parts['hat:straw-hat'] > 0, 'straw-hat');
  assert.equal(manifest.parts['hair:straight-short'] || 0, 0);
  assert.equal(manifest.parts['hair:spiky-short'] || 0, 0);
  for (const id of ['scholar', 'pirate', 'druid', 'viking', 'tuxedo', 'samurai', 'grand-archmage', 'realm-sovereign']) assert.ok(manifest.parts[`outfit:${id}`] > 0, id);
  for (const id of ['suit', 'evening-gown', 'royal-heir', 'classy-dress']) assert.equal(manifest.parts[`outfit:${id}`] || 0, 0, id);
  assert.equal(manifest.parts['accessory:pierced-ears'] || 0, 0);
  assert.ok(manifest.parts['accessory:pirate-eyepatch'] > 0, 'pirate-eyepatch');
  for (const id of ['templar-dagger', 'battle-axe', 'medieval-sword', 'lore-lantern', 'spell-grimoire', 'metal-wand', 'hunting-bow',
    'japanese-blade', 'war-hammer', 'wooden-staff', 'knight-spear', 'royal-scepter', 'epic-sword']) assert.ok(manifest.parts[`weapon:${id}`] > 0, id);
  for (const id of ['wooden-shield', 'stop-shield', 'police-shield', 'knight-shield', 'roman-shield', 'viking-shield', 'hero-shield', 'american-shield', 'dragon-shield', 'crystal-shield']) assert.ok(manifest.parts[`shield:${id}`] > 0, id);
  for (const id of ['classic-shoes', 'flip-flops', 'sneakers', 'rain-boots', 'leather-boots', 'adventurer-boots', 'gladiator-sandals', 'dress-shoes', 'cowboy-boots']) assert.ok(manifest.parts[`shoes:${id}`] > 0, id);
});

test('browser catalogues stay inside the deployed page sub-path', () => {
  assert.equal(resolveAssetBase('https://classodyssey.com/').href, 'https://classodyssey.com/assets/');
  assert.equal(resolveAssetBase('https://www.thomaswunsche.com/classodyssey/').href, 'https://www.thomaswunsche.com/classodyssey/assets/');
  assert.equal(resolveAssetBase('https://www.thomaswunsche.com/classodyssey/items-3d.html').href, 'https://www.thomaswunsche.com/classodyssey/assets/');
});

test('baked fallback portraits match the live base so the old base never flashes', () => {
  assert.equal(PORTRAIT_REVISION, `${BASE_CATALOGUE_REVISION}-front-hd`);
  const report = JSON.parse(readFileSync(new URL('previews/manifest.json', root)));
  assert.equal(report.portraitRevision, PORTRAIT_REVISION);
  for (const persona of ['male', 'female']) {
    assert.match(report.portraits[persona].renderer, /stylized-v19/);
    const file = readFileSync(new URL(`previews/${report.portraits[persona].file}`, root));
    assert.equal(file.toString('ascii', 0, 4), 'RIFF');
  }
});

test('every modeled item has a real item-only WebP rendered from this catalogue', () => {
  const report = JSON.parse(readFileSync(new URL('previews/manifest.json',root)));
  assert.equal(report.revision, CATALOGUE_REVISION);
  assert.equal(report.catalogueSha256, createHash('sha256').update(readFileSync(new URL('catalogue.glb',root))).digest('hex'));
  assert.deepEqual(Object.keys(report.items).sort(), modeledItemIds().sort());
  for (const id of modeledItemIds()) {
    const entry=report.items[id];
    assert.equal(entry.containsBody,false);
    assert.ok(entry.meshCount > 0);
    const data=readFileSync(new URL(`previews/${entry.file}`,root));
    assert.equal(data.toString('ascii',0,4),'RIFF');
    assert.equal(data.toString('ascii',8,12),'WEBP');
    assert.ok(data.length > 1000 && data.length < 150000, id);
    const html=renderItemThumbnail(SHOP_ITEMS.find(item=>item.id===id));
    assert.match(html,/data-item-thumbnail=/);
    assert.doesNotMatch(html,/avatar|portrait|<svg/);
  }
});

test('isolated previews hide the real body and every other slot for both personas', () => {
  const parts=catalogue().nodes.filter(node=>node.mesh !== undefined).map(node=>node.extras);
  for (const item of SHOP_ITEMS.filter(item=>modeledItemIds().includes(item.id))) for (const persona of ['male','female']) {
    const look={...DEFAULT_LOOK,persona,hat:'steel-helm',preview:{slot:item.type,id:item.id}};
    const visible=parts.filter(data=>visiblePart(data,look));
    assert.ok(visible.length, item.id);
    assert.ok(visible.every(data=>data.shop_slot === item.type && data.shop_id === item.id && (item.type === 'pet' ? !data.fit_persona : data.fit_persona === persona)));
    if(item.type==='hair') assert.ok(visible.every(data=>data.hat_fit==='open'));
  }
});

test('picker, fallback portraits and shop markup use current assets and preserve pupil data', () => {
  const classroom=getCurrentClass(createInitialState());
  const pupil={...classroom.pupils[0],name:'Alex <script>',hat:'wizard-hat',hairColor:'blue-hair'};
  const before=structuredClone(pupil);
  const picker=renderOdysseyStudent({classroom:{...classroom,pupils:[pupil]},ui:{query:''},pupil:null});
  assert.match(picker,/data-hero-portrait/);
  assert.match(picker,/items-3d\/previews\/portraits\/male\.webp/);
  assert.doesNotMatch(picker,/assets\/wardrobe\/|<script>/);
  assert.match(renderHeroPortrait(pupil),/wizard-hat/);
  const shop=renderOdysseyShop(pupil,{shopCategory:'hat',shopPreview:'wizard-hat',angle:'quarter'});
  assert.match(shop,/&quot;preview&quot;:\{&quot;slot&quot;:&quot;hat&quot;/);
  assert.match(shop,/items\/wizard-hat\.webp/);
  assert.doesNotMatch(shop,/data-hero-portrait|assets\/wardrobe\/|<svg class="avatar/);
  assert.deepEqual(pupil,before);
});

test('refined catalogue exports PBR fibre and facial maps', () => {
  const gltf=catalogue();
  const materials=gltf.materials;
  assert.ok(materials.some(mat=>mat.extras?.base_skin_map === 'skin' && mat.normalTexture && mat.pbrMetallicRoughness.metallicRoughnessTexture));
  assert.ok(materials.some(mat=>mat.extras?.base_skin_map === 'head' && mat.normalTexture));
});

test('3D workshop server exposes character, item and pet catalogues', () => {
  const server = readFileSync(new URL('../tools/serve-items-3d.mjs', import.meta.url), 'utf8');
  for (const prefix of ['/assets/items-3d/', '/assets/character-stylized/', '/assets/pets/']) {
    assert.ok(server.includes(prefix), `workshop server must serve ${prefix}`);
  }
});
