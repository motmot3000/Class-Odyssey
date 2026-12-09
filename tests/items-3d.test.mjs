import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import test from 'node:test';
import { Matrix4, Quaternion, Vector3 } from 'three';
import { getShopItem, getShopItems } from '../src/domain.mjs';
import { DEFAULT_LOOK, PRESETS, visiblePart, lookFromParams, modeledItemIds } from '../src/items-3d-model.mjs';

function readGlb(filename = '../assets/items-3d/catalogue.glb') {
  const data = readFileSync(new URL(filename, import.meta.url));
  assert.equal(data.readUInt32LE(0), 0x46546c67);
  assert.equal(data.readUInt32LE(4), 2);
  assert.equal(data.readUInt32LE(8), data.length);
  const gltf = JSON.parse(data.subarray(20, 20 + data.readUInt32LE(12)).toString());
  gltf.binary = data.subarray(28 + data.readUInt32LE(12));
  return gltf;
}

function worldMeshes(gltf, callback) {
  function visit(index, parent, inherited = {}) {
    const node = gltf.nodes[index];
    const local = node.matrix ? new Matrix4().fromArray(node.matrix) : new Matrix4().compose(
      new Vector3().fromArray(node.translation || [0,0,0]), new Quaternion().fromArray(node.rotation || [0,0,0,1]), new Vector3().fromArray(node.scale || [1,1,1])
    );
    const world = parent.clone().multiply(local);
    const data = { ...inherited, ...node.extras };
    for (const primitive of gltf.meshes?.[node.mesh]?.primitives || []) callback(node, primitive, world, data);
    for (const child of node.children || []) visit(child, world, data);
  }
  for (const index of gltf.scenes[gltf.scene || 0].nodes || []) visit(index, new Matrix4());
}

function positions(gltf, accessor, matrix) {
  const view = gltf.bufferViews[accessor.bufferView];
  const offset = (view.byteOffset || 0) + (accessor.byteOffset || 0);
  const stride = view.byteStride || 12;
  assert.equal(accessor.componentType, 5126);
  return Array.from({ length: accessor.count }, (_, i) => new Vector3(...[0,4,8].map(delta => gltf.binary.readFloatLE(offset+i*stride+delta))).applyMatrix4(matrix));
}

test('the real GLB covers every current modeled catalogue item and only the intended base', () => {
  const gltf = readGlb();
  const parts = gltf.nodes.filter(node => node.mesh !== undefined);
  const ids = new Set(parts.map(node => node.extras?.shop_id));
for (const id of modeledItemIds().filter(id => getShopItem(id).type !== 'pet')) assert.ok(ids.has(id), `Missing 3D item: ${id}`);
  assert.equal(modeledItemIds().length, 79);
  for (const node of parts) {
    assert.ok(node.extras?.shop_slot, `Untagged source mesh: ${node.name}`);
    assert.ok(['core', 'persona', 'outfit', 'hat', 'weapon', 'shield', 'shoes', 'hair', 'accessory'].includes(node.extras.shop_slot));
    assert.ok(['male','female'].includes(node.extras.fit_persona), `Missing body fit: ${node.name}`);
  }
  for (const id of ['straight-short', 'spiky-short', 'buzz-cut', 'monk-cut']) assert.equal(ids.has(id), false);
  assert.equal(gltf.skins?.length || 0, 0);
});

test('every hero wears exactly one pair of ears: human by default, or the ear accessory', () => {
  for (const file of [undefined, '../assets/character-stylized/catalogue.glb']) {
    const parts = readGlb(file).nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
    for (const persona of ['male', 'female']) {
      for (const [accessory, style] of [['no-accessory', 'human'], ['elf-ears', 'elf']]) {
        const visible = parts.filter(data => visiblePart(data, { ...DEFAULT_LOOK, persona, accessory }));
        const ears = visible.filter(data => data.part === 'ears');
        assert.equal(ears.length, 1, `${persona} ${accessory}`);
        assert.equal(ears[0].ear_style, style);
      }
    }
  }
});

test('all equipment retains human-scale world bounds, including the transformed back sword', () => {
  const gltf = readGlb();
  function visit(index, parent) {
    const node = gltf.nodes[index];
    const local = node.matrix ? new Matrix4().fromArray(node.matrix) : new Matrix4().compose(
      new Vector3().fromArray(node.translation || [0, 0, 0]),
      new Quaternion().fromArray(node.rotation || [0, 0, 0, 1]),
      new Vector3().fromArray(node.scale || [1, 1, 1])
    );
    const world = parent.clone().multiply(local);
    for (const primitive of gltf.meshes?.[node.mesh]?.primitives || []) {
      const accessor = gltf.accessors[primitive.attributes.POSITION];
      for (const x of [accessor.min[0], accessor.max[0]]) {
        for (const y of [accessor.min[1], accessor.max[1]]) {
          for (const z of [accessor.min[2], accessor.max[2]]) {
            const p = new Vector3(x, y, z).applyMatrix4(world);
            // A weapon held ready points forward: the longest blade reaches ~.81 m.
            const reach = node.extras?.shop_slot === 'weapon' ? .9 : .7;
            assert.ok(Math.abs(p.x) < 1 && p.y > -.03 && p.y < 2.22 && Math.abs(p.z) < reach, `${node.name} escaped fitted bounds: ${p.toArray()}`);
          }
        }
      }
    }
    for (const child of node.children || []) visit(child, world);
  }
  for (const root of gltf.scenes[gltf.scene || 0].nodes) visit(root, new Matrix4());
});

test('hair under a closed crown stays flush under the hat fitting plane', () => {
  const gltf = readGlb();
  const manifest = JSON.parse(readFileSync(new URL('../assets/items-3d/manifest.json', import.meta.url)));
  worldMeshes(gltf, (node, primitive, world, data) => {
    if (data.shop_slot !== 'hair' || data.hat_fit !== 'covered') return;
    const inverse = new Matrix4().fromArray(data.template_to_character).invert();
    for (const point of positions(gltf, gltf.accessors[primitive.attributes.POSITION], world)) {
      point.applyMatrix4(inverse);
      assert.ok(point.y <= manifest.headFit.under_hat_z + .0001, `${node.name} extends above the hat fitting plane`);
    }
  });
});

test('hat fit, haircuts and both personas select exactly one variant from actual GLB parts', () => {
  const parts = readGlb().nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
  for (const persona of ['male', 'female']) {
    for (const hat of getShopItems('hat')) {
      for (const hair of getShopItems('hair')) {
        const look = { ...DEFAULT_LOOK, persona, hat: hat.id, hair: hair.id };
        const visible = parts.filter(part => visiblePart(part, look));
        assert.deepEqual([...new Set(visible.filter(part => part.shop_slot === 'persona').map(part => part.shop_id))], [persona]);
        const hairs = visible.filter(part => part.shop_slot === 'hair');
        if (hair.id === 'bald' || hat.id === 'steel-helm') assert.equal(hairs.length, 0);
        else {
          assert.ok(hairs.length > 0, `Missing hair: ${hair.id}/${hat.id}`);
          assert.ok(hairs.every(part => part.shop_id === hair.id));
          assert.equal(new Set(hairs.map(part => part.hat_fit)).size, 1);
        }
      }
    }
  }
});

test('the Santa hat and Straw hat ship for both personas in both catalogues and tuck every haircut under their cuff', () => {
  for (const file of [undefined, '../assets/character-stylized/catalogue.glb']) {
    const parts = readGlb(file).nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
    for (const persona of ['male', 'female']) {
      for (const hatId of ['santa-hat', 'straw-hat']) {
        const hat = parts.filter(data => data.shop_slot === 'hat' && data.shop_id === hatId && data.fit_persona === persona);
        assert.ok(hat.length > 0, `${persona} ${hatId}`);
        assert.ok(hat.every(data => data.attachment === 'hat_seat'));
        for (const hair of ['short', 'long', 'medium-cut', 'curly', 'spiky', 'bun', 'ponytail']) {
          const visible = parts.filter(data => visiblePart(data, { ...DEFAULT_LOOK, persona, hat: hatId, hair }));
          assert.ok(visible.some(data => data.shop_id === hatId));
          const hairs = visible.filter(data => data.shop_slot === 'hair');
          assert.ok(hairs.length > 0 && hairs.every(data => data.hat_fit === 'covered'), `${persona} ${hatId} ${hair}`);
        }
      }
    }
  }
});

test('all seven shared haircuts ship while retired ones stay out', () => {
  const parts = readGlb().nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
  const expected = ['bun', 'curly', 'long', 'medium-cut', 'ponytail', 'short', 'spiky'];
  const shipped = [...new Set(parts.filter(part => part.shop_slot === 'hair').map(part => part.shop_id))].sort();
  assert.deepEqual(shipped, expected);
  for (const hair of expected) {
    for (const persona of ['male', 'female']) {
      const visible = parts.filter(part => part.shop_slot === 'hair' && part.fit_persona === persona
        && visiblePart(part, { ...DEFAULT_LOOK, persona, hair }));
      assert.ok(visible.length > 0, `${persona} must wear ${hair}`);
    }
  }
  for (const removed of ['braided', 'straight-short']) {
    assert.ok(!parts.some(part => part.shop_id === removed), `${removed} is withdrawn`);
  }
});

test('a held item closes its hand: open hands and fists swap per side', () => {
  for (const file of [undefined, '../assets/character-stylized/catalogue.glb']) {
    const parts = readGlb(file).nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
    for (const persona of ['male', 'female']) {
      const hands = (look, part) => parts.filter(data => ['hand', 'fist'].includes(data.part) && visiblePart(data, { ...DEFAULT_LOOK, persona, ...look }))
        .filter(data => data.part === part).map(data => data.hand_side).sort();
      assert.deepEqual(hands({}, 'hand'), ['left', 'right']);
      assert.deepEqual(hands({}, 'fist'), []);
      assert.deepEqual(hands({ weapon: 'epic-sword' }, 'fist'), ['right']);
      assert.deepEqual(hands({ weapon: 'epic-sword' }, 'hand'), ['left']);
      assert.deepEqual(hands({ weapon: 'templar-dagger', shield: 'hero-shield' }, 'fist'), ['left', 'right']);
      assert.deepEqual(hands({ shield: 'wooden-shield' }, 'hand'), ['right']);
      for (const shieldId of ['stop-shield', 'police-shield', 'roman-shield', 'viking-shield', 'american-shield', 'dragon-shield', 'crystal-shield']) {
        assert.deepEqual(hands({ shield: shieldId }, 'fist'), ['left'], `${persona} ${shieldId}`);
        const shown = parts.filter(data => visiblePart(data, { ...DEFAULT_LOOK, persona, shield: shieldId }) && data.shop_slot === 'shield');
        assert.equal(shown.length, 2, `${persona} ${shieldId} should ship board + handle`);
        assert.ok(shown.every(data => data.shop_id === shieldId && data.attachment === 'grip_left'), `${persona} ${shieldId}`);
      }
      const held = parts.filter(data => visiblePart(data, { ...DEFAULT_LOOK, persona, weapon: 'medieval-sword', shield: 'knight-shield' }) && ['weapon', 'shield'].includes(data.shop_slot));
      assert.deepEqual(held.map(data => data.shop_id).sort(), ['knight-shield', 'medieval-sword']);
    }
  }
});

test('the weapon arm bends as its weapon asks: ready for blades and wands, level for a staff', () => {
  for (const file of [undefined, '../assets/character-stylized/catalogue.glb']) {
    const parts = readGlb(file).nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
    for (const persona of ['male', 'female']) {
      const arms = (weapon) => [...new Set(parts.filter(data => data.arm_pose && visiblePart(data, { ...DEFAULT_LOOK, persona, weapon }))
        .map(data => data.arm_pose))];
      assert.deepEqual(arms('no-weapon'), ['straight']);
      assert.deepEqual(arms('japanese-blade'), ['ready']);
      assert.deepEqual(arms('metal-wand'), ['ready']);
      const staffWeapons = ['wooden-staff', 'lore-lantern', 'knight-spear', 'hunting-bow', 'spell-grimoire'];
      for (const weapon of staffWeapons) assert.deepEqual(arms(weapon), ['staff'], weapon);
      for (const weapon of ['battle-axe', 'war-hammer', 'royal-scepter']) assert.deepEqual(arms(weapon), ['ready'], weapon);
      // Each weapon rides the fist of the bend it asks for.
      for (const data of parts.filter(data => data.shop_slot === 'weapon' && data.fit_persona === persona)) {
        assert.equal(data.held_arm_pose, staffWeapons.includes(data.shop_id) ? 'staff' : 'ready', data.shop_id);
      }
    }
  }
});

test('the bent weapon arm carries what lies on or round the forearm, never the hips', () => {
  for (const file of [undefined, '../assets/character-stylized/catalogue.glb']) {
    const bent = readGlb(file).nodes.filter(node => node.mesh !== undefined && node.extras?.arm_pose);
    // Hip armour, belts and skirts hang by the hand: they stay when it rises.
    assert.deepEqual(bent.map(node => node.name).filter(name => /tasset|fauld|belt|bead|kusazuri|sash|satchel|pouch|scabbard|mantle/.test(name)), []);
    // A bell cuff rises whole with the forearm, its gold trim included.
    for (const persona of ['male', 'female']) {
      for (const outfit of ['grammar-mage', 'black-mage', 'healer', 'grand-archmage']) {
        assert.ok(bent.some(node => node.extras.fit_persona === persona && node.extras.shop_id === outfit && node.extras.arm_pose === 'ready'
          && node.name.includes('bell cuff gold trim')), `${persona} ${outfit}`);
      }
    }
  }
});

test('the bow carries its quiver on the back: snug on a plain tunic, out over a cape', () => {
  for (const file of [undefined, '../assets/character-stylized/catalogue.glb']) {
    const parts = readGlb(file).nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
    for (const persona of ['male', 'female']) {
      const quivers = (look) => parts.filter(data => data.part === 'back' && visiblePart(data, { ...DEFAULT_LOOK, persona, ...look }));
      assert.deepEqual(quivers({ weapon: 'hunting-bow', skin: 'starter' }).map(data => data.back_fit), ['close']);
      assert.deepEqual(quivers({ weapon: 'hunting-bow', skin: 'honor-knight' }).map(data => data.back_fit), ['cape']);
      assert.deepEqual(quivers({ preview: { slot: 'weapon', id: 'hunting-bow' } }).map(data => data.back_fit), ['close']);
      assert.deepEqual(quivers({ weapon: 'medieval-sword' }), []);
      assert.ok(quivers({ weapon: 'hunting-bow' }).every(data => data.shop_id === 'hunting-bow' && data.attachment === 'back'));
    }
  }
});

test('items-only export excludes the welded body but keeps the equipped models', () => {
  const parts = readGlb().nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
  for (const preset of Object.values(PRESETS)) {
    const look = { ...DEFAULT_LOOK, ...preset };
    const exported = parts.filter(part => visiblePart(part, look, true));
    assert.ok(exported.length > 0);
    assert.ok(exported.every(part => !['core', 'persona', 'hand'].includes(part.shop_slot)));
    for (const id of Object.values(preset).filter(id => id !== 'no-hat')) assert.ok(exported.some(part => part.shop_id === id));
  }
});

test('the catalogue is rebuilt from the delivered base-v2 files and pose contract', () => {
  const manifest = JSON.parse(readFileSync(new URL('../assets/items-3d/manifest.json', import.meta.url)));
  const contract = readFileSync(new URL('../assets/characters-base/manifest.json', import.meta.url));
  const source = JSON.parse(contract);
  assert.equal(manifest.sourceRevision, source.revision);
  assert.deepEqual(manifest.sourcePose, source.pose);
  assert.equal(manifest.sourcePose.armsFromT, 82);
  assert.equal(manifest.anchorManifestSha256, createHash('sha256').update(contract).digest('hex'));
  for (const gender of ['boy','girl']) {
    const bytes = readFileSync(new URL(`../assets/characters-base/${gender}-medium.glb`, import.meta.url));
    assert.equal(manifest.sourceSha256[`${gender}-medium.glb`], createHash('sha256').update(bytes).digest('hex'));
  }
});

test('the build inputs are the delivered bases themselves, pinned by SHA-256', () => {
  // One physical copy: the builder reads assets/characters-base in place and
  // refuses any base or contract that drifts from these pins.
  const pins = JSON.parse(readFileSync(new URL('../assets/items-3d/sources/provenance.json', import.meta.url))).sha256;
  assert.deepEqual(Object.keys(pins).sort(), ['boy-medium.glb', 'girl-medium.glb', 'manifest.json']);
  for (const [name, sha256] of Object.entries(pins)) {
    const bytes = readFileSync(new URL(`../assets/characters-base/${name}`, import.meta.url));
    assert.equal(createHash('sha256').update(bytes).digest('hex'), sha256, `${name} drifted from its pin`);
  }
  const sources = readdirSync(new URL('../assets/items-3d/sources/', import.meta.url));
  assert.deepEqual(sources.filter(name => name in pins), [], 'no second copy of the bases or contract');
});

test('the shipped bodies match the validated athletic silhouettes exactly', () => {
  const catalogue = readGlb();
  // The approved faces are frozen in assets/characters-approved/faces-v1 and
  // the athletic silhouettes are the validated body pass over them. The live
  // catalogue must reproduce those approved meshes vertex for vertex, which
  // also proves the protected face and hair regions were carried over.
  // The delivered ears now ship apart from the skin: the elf-ears accessory
  // carries them untouched, so skin + elf ears must still match exactly.
  for (const [persona, gender] of [['male','boy'],['female','girl']]) {
    const reference = readGlb(`../assets/character-detail-study/${gender}-athletic.glb`);
    const collect = (gltf, fitted) => {
      const points = new Set();
      worldMeshes(gltf, (node, primitive, world, data) => {
        const deliveredEars = fitted && data.part === 'ears' && data.ear_style === 'elf';
        // The open hands ship apart too (a fist replaces them when holding).
        const openHands = fitted && data.part === 'hand';
        if (data.part !== 'skin' && !deliveredEars && !openHands) return;
        // The weapon forearm also ships bent up; the hanging one is the body.
        if (fitted && data.arm_pose && data.arm_pose !== 'straight') return;
        if (fitted && data.fit_persona !== persona) return;
        for (const p of positions(gltf, gltf.accessors[primitive.attributes.POSITION], world)) {
          points.add(p.toArray().map(v => Math.round(v*10000)).join(','));
        }
      });
      return points;
    };
    const approved = collect(reference, false);
    const shipped = collect(catalogue, true);
    assert.ok(approved.size > 1000, `${gender} has too little approved body to check`);
    assert.deepEqual(shipped, approved, `${gender} catalogue body differs from the approved silhouette`);
  }
});

test('both base characters have a slightly slimmer posterior hip profile', () => {
  const catalogue = readGlb();
  for (const [persona, gender] of [['male','boy'],['female','girl']]) {
    const source = readGlb(`../assets/characters-base/${gender}-medium.glb`);
    const posterior = (gltf, isSource) => {
      const depths=[];
      worldMeshes(gltf, (node, primitive, world, data) => {
        if (!isSource && data.fit_persona !== persona) return;
        if (data.part !== 'skin' && !node.name.includes('Pant_')) return;
        for (const p of positions(gltf,gltf.accessors[primitive.attributes.POSITION],world)) {
          if (p.y>.78 && p.y<.93 && p.z<0 && Math.abs(p.x)<.16) depths.push(-p.z);
        }
      });
      assert.ok(depths.length>10, `${gender}: posterior profile missing`);
      return Math.max(...depths);
    };
    const before=posterior(source,true), after=posterior(catalogue,false);
    assert.ok(after<before-.015, `${gender}: posterior volume was not reduced`);
    assert.ok(after>before*.55, `${gender}: posterior reduction is excessive`);
    assert.ok(after<before*.80, `${gender}: posterior reduction is not the approved athletic profile`);
  }
});

test('open crowns keep complete hairstyles instead of chopping off the top of the hair', () => {
  const parts = readGlb().nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
  for (const hair of ['short', 'long', 'medium-cut', 'spiky', 'bun']) {
    for (const hat of ['gold-crown']) {
      const visible = parts.filter(part => part.shop_slot === 'hair' && visiblePart(part, { ...DEFAULT_LOOK, hair, hat }));
      assert.ok(visible.length > 0);
      assert.ok(visible.every(part => part.hat_fit === 'crowned'));
    }
  }
});

test('the shipped catalogue ships the supplied haircuts and a plain starter outfit', () => {
  const gltf = readGlb();
  const nodes = gltf.nodes.filter(node => node.mesh !== undefined);
  const hairs = new Set(nodes.filter(node => node.extras?.shop_slot === 'hair').map(node => node.extras.shop_id));
  assert.deepEqual([...hairs].sort(), ['bun', 'curly', 'long', 'medium-cut', 'ponytail', 'short', 'spiky']);
  for (const banned of ['neckerchief', 'scout scarf', 'compass fastening']) {
    assert.ok(!nodes.some(node => node.name.toLowerCase().includes(banned)), `starter outfit still contains ${banned}`);
  }
});

test('head and held item mounts match each character’s anatomical anchors', () => {
  const contract = JSON.parse(readFileSync(new URL('../assets/characters-base/manifest.json', import.meta.url)));
  const parts = readGlb().nodes.filter(node => node.mesh !== undefined).map(node => node.extras);
  for (const part of parts.filter(data => ['hair','hat','weapon','shield'].includes(data.shop_slot))) {
    const gender = part.fit_persona === 'male' ? 'boy' : 'girl';
    const expected = contract.characters[gender].anchors[part.attachment]?.world;
    assert.ok(expected, `Unknown mount ${part.attachment}`);
    assert.ok(part.attachment_origin.every((v,i) => Math.abs(v-expected.position[i]) < .000001));
    assert.ok(part.attachment_quaternion.every((v,i) => Math.abs(v-expected.quaternion[i]) < .000001));
    if (['hair','hat'].includes(part.shop_slot)) assert.equal(part.attachment, 'hat_seat');
    if (part.shop_id === 'pencil-sword') assert.equal(part.attachment, 'grip_right');
    if (part.shop_id === 'star-shield') assert.equal(part.attachment, 'wrist_left');
    // A bow's quiver rides the back anchor; every other weapon part is in the fist.
    if (part.shop_slot === 'weapon') assert.equal(part.attachment, part.part === 'back' ? 'back' : 'grip_right');
    if (part.shop_slot === 'shield') assert.equal(part.attachment, 'grip_left');
  }
});

test('shareable looks validate item categories and preserve colour independently of the haircut', () => {
  const look = lookFromParams(new URLSearchParams('persona=female&hair=braided&hairColor=blue-hair&skin=word-wand&hat=monk-cut&tone=dark'));
  assert.equal(look.persona, 'female');
  assert.equal(look.hair, DEFAULT_LOOK.hair);
  assert.equal(look.hairColor, 'blue-hair');
  assert.equal(look.tone, 'dark');
  assert.equal(look.skin, DEFAULT_LOOK.skin);
  assert.equal(look.hat, DEFAULT_LOOK.hat);
  assert.equal(lookFromParams(new URLSearchParams('hair=curly')).hair, 'curly');
  assert.equal(lookFromParams(new URLSearchParams('hair=ponytail&hat=straw-hat&pet=royal-pony')).hair, 'ponytail');
  // A retired haircut in an old link falls back to the default cut.
  assert.equal(lookFromParams(new URLSearchParams('hair=royal-hair')).hair, DEFAULT_LOOK.hair);
});

test('every outfit hides its continuous waist edge inside the belt and has no old central tunic tail', () => {
  const gltf=readGlb();
  const skirts=new Set(), tops=new Set();
  worldMeshes(gltf,(node,primitive,world,data)=>{
    if(data.shop_slot!=='outfit') return;
    const points=positions(gltf,gltf.accessors[primitive.attributes.POSITION],world);
    const key=`${data.fit_persona}:${data.shop_id}`;
    if(node.name.includes('continuous waist-fitted tunic skirt')){
      skirts.add(key);
      assert.ok(Math.max(...points.map(p=>p.y))<1.047,`${key}: upper rim must remain below belt top`);
      assert.equal(data.waist_profile,'same anatomical contour as the belt');
    }
    if(node.name.includes('fitted long-sleeve tunic')){
      tops.add(key);
      assert.ok(points.every(p=>Math.abs(p.x)>=.10||p.y>=1.0299),`${key}: old torso tail remains below waist`);
    }
  });
  assert.equal(skirts.size,40);
  assert.equal(tops.size,40);
});

test('armoured outfits share one forged harness: breast and back plates, lames, cops and leg armour',()=>{
  const nodes=readGlb().nodes.filter(node=>node.mesh!==undefined);
  for(const persona of ['male','female']) for(const id of ['story-keeper','honor-knight','horse-keeper','realm-sovereign']){
    // Weapon-arm variants (arm_pose) duplicate the forearm pieces for each
    // held-item pose, and a piece lying wholly round the forearm ships only
    // as those variants; count each piece of the construction once.
    const parts=nodes.filter(node=>node.extras?.fit_persona===persona&&node.extras?.shop_id===id);
    const kind=name=>new Set(parts.filter(node=>node.extras.armour_construction===name).map(node=>node.name.split(' • ')[0])).size;
    assert.equal(kind('anatomical fitted plate'),2,`${id}: one breastplate and one back plate`);
    assert.equal(kind('fauld lame'),3);
    assert.equal(kind('culet lame'),2);
    assert.equal(kind('articulated shoulder'),8);
    assert.equal(kind('rerebrace'),2);
    assert.equal(kind('couter'),2);
    assert.equal(kind('contoured greave'),2);
    assert.equal(kind('cuisse'),2);
    assert.equal(kind('poleyn'),2);
    assert.equal(kind('vambrace'),2);
    assert.equal(kind('gorget'),2);
    assert.ok(parts.some(node=>node.name.includes('hinge rivet')));
  }
  // The Knight is the Warrior's construction with more plates and gilding.
  const count=id=>nodes.filter(node=>node.extras?.fit_persona==='male'&&node.extras?.shop_id===id).length;
  assert.ok(count('honor-knight')>count('story-keeper'));
  assert.ok(count('horse-keeper')>count('honor-knight'));
  assert.ok(nodes.some(node=>node.extras?.shop_id==='honor-knight'&&node.name.includes('gilded breast ridge')));
  assert.ok(nodes.some(node=>node.extras?.shop_id==='horse-keeper'&&node.name.includes('horseshoe')));
  assert.ok(nodes.some(node=>node.extras?.shop_id==='realm-sovereign'&&node.name.includes('ermine')));
});

test('outfits unlock from level 1 to 12, then the King at level 15', () => {
  const outfits = getShopItems('outfit').filter(outfit => outfit.id !== 'starter');
  // Level 4 has no outfit of its own since the Classy Dress left and the Warrior moved to 5.
  assert.deepEqual([...new Set(outfits.map(outfit => outfit.minLevel))], [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 15]);
  assert.equal(outfits.length, 19);
  const nodes = readGlb().nodes.filter(node => node.mesh !== undefined && node.extras?.fit_persona === 'male');
  const pieces = id => nodes.filter(node => node.extras.shop_id === id).length;
  // Beginner tops stay light; the late outfits are the richest.
  assert.ok(pieces('bard') < pieces('vocab-ranger'));
  for (const late of ['cartographer', 'soccer-kit', 'healer', 'alchemist', 'samurai', 'realm-sovereign']) assert.ok(pieces(late) > pieces('grammar-mage'), late);
  assert.equal(Math.max(...outfits.map(outfit => pieces(outfit.id))), pieces('horse-keeper'));
});

test('full outfits replace the trousers while interchangeable shoes swap cleanly on both heroes', () => {
  const nodes = readGlb().nodes.filter(node => node.mesh !== undefined);
  const core = nodes.filter(node => node.extras?.shop_slot === 'core');
  for (const persona of ['male', 'female']) {
    const mine = core.filter(node => node.extras.fit_persona === persona);
    assert.deepEqual(mine.map(node => node.extras.core_part).sort(), ['trousers']);
  }
  const full = [
    'grammar-mage', 'scholar', 'story-keeper', 'black-mage', 'pirate',
    'honor-knight', 'druid', 'cartographer', 'soccer-kit', 'healer', 'viking',
    'alchemist', 'tuxedo', 'horse-keeper', 'samurai', 'grand-archmage', 'realm-sovereign'
  ];
  for (const outfit of getShopItems('outfit')) {
    assert.equal(Boolean(outfit.coversLegs), full.includes(outfit.id), `${outfit.id} leg coverage`);
    for (const persona of ['male', 'female']) {
      const look = { ...DEFAULT_LOOK, persona, skin: outfit.id };
      const visible = core.map(node => node.extras).filter(part => visiblePart(part, look));
      assert.deepEqual(visible.map(part => part.core_part).sort(), outfit.coversLegs ? [] : ['trousers']);
      if (outfit.coversLegs) {
        const legs = nodes.filter(node => node.extras?.fit_persona === persona && node.extras?.shop_id === outfit.id && node.name.includes('fitted hose'));
        assert.equal(legs.length, 3, `${persona}/${outfit.id} needs two hose legs and a seat`);
      }
    }
  }
  const shoeNodes = nodes.filter(node => node.extras?.shop_slot === 'shoes');
  for (const shoe of getShopItems('shoes')) {
    for (const persona of ['male', 'female']) {
      const look = { ...DEFAULT_LOOK, persona, shoes: shoe.id };
      const shown = shoeNodes.filter(node => visiblePart(node.extras, look));
      assert.ok(shown.length > 0, `${persona}/${shoe.id} missing shoe geometry`);
      assert.ok(shown.every(node => node.extras.shop_id === shoe.id));
    }
  }
});

// Catalogue hygiene and fit guards (tools/blender/catalogue_hygiene.py,
// bard_gear, headwear.tuck_under_opening, headwear.goggles). Both delivered
// catalogues by default; CATALOGUE_HYGIENE_DIRS (comma-separated, from the
// repository root) points them at review builds instead.
const HYGIENE_DIRS = (process.env.CATALOGUE_HYGIENE_DIRS || 'assets/items-3d,assets/character-stylized')
  .split(',').map(dir => dir.trim()).filter(Boolean);
const hygieneCache = new Map();
function hygieneGlb(dir) {
  if (!hygieneCache.has(dir)) hygieneCache.set(dir, readGlb(`../${dir}/catalogue.glb`));
  return hygieneCache.get(dir);
}

function viewBytes(gltf, index) {
  const view = gltf.bufferViews[index];
  return gltf.binary.subarray(view.byteOffset || 0, (view.byteOffset || 0) + view.byteLength);
}

function textureRefs(node, path = '') {
  const refs = [];
  for (const [key, value] of Object.entries(node || {})) {
    if (!value || typeof value !== 'object') continue;
    if (key.endsWith('Texture') && Number.isInteger(value.index)) refs.push([path + key, value]);
    else refs.push(...textureRefs(value, `${path}${key}.`));
  }
  return refs;
}

function cornersBox(gltf, primitive, matrix) {
  const accessor = gltf.accessors[primitive.attributes.POSITION];
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const x of [accessor.min[0], accessor.max[0]]) {
    for (const y of [accessor.min[1], accessor.max[1]]) {
      for (const z of [accessor.min[2], accessor.max[2]]) {
        const p = new Vector3(x, y, z).applyMatrix4(matrix).toArray();
        for (let i = 0; i < 3; i++) { min[i] = Math.min(min[i], p[i]); max[i] = Math.max(max[i], p[i]); }
      }
    }
  }
  return { min, max };
}

// Closed, consistently wound and outward: positions welded exactly, every
// edge walked as often in one direction as in the other (no boundary, no
// flipped face), a positive volume per shell.
function closedOutward(gltf, primitive) {
  const accessor = gltf.accessors[primitive.attributes.POSITION];
  const view = gltf.bufferViews[accessor.bufferView];
  const stride = view.byteStride || 12;
  const base = (view.byteOffset || 0) + (accessor.byteOffset || 0);
  const weld = new Map(), ids = new Int32Array(accessor.count), points = [];
  for (let i = 0; i < accessor.count; i++) {
    const offset = base + i * stride;
    const key = gltf.binary.toString('latin1', offset, offset + 12);
    let id = weld.get(key);
    if (id === undefined) {
      id = points.length;
      weld.set(key, id);
      points.push([0, 4, 8].map(delta => gltf.binary.readFloatLE(offset + delta)));
    }
    ids[i] = id;
  }
  const indexAccessor = gltf.accessors[primitive.indices];
  const indexView = gltf.bufferViews[indexAccessor.bufferView];
  const indexBase = (indexView.byteOffset || 0) + (indexAccessor.byteOffset || 0);
  const read = indexAccessor.componentType === 5125 ? i => gltf.binary.readUInt32LE(indexBase + i * 4)
    : i => gltf.binary.readUInt16LE(indexBase + i * 2);
  const n = points.length, balance = new Map(), parent = Int32Array.from({ length: n }, (_, i) => i);
  const root = i => { while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; } return i; };
  const triangles = [];
  for (let t = 0; t < indexAccessor.count; t += 3) {
    const tri = [ids[read(t)], ids[read(t + 1)], ids[read(t + 2)]];
    for (let k = 0; k < 3; k++) {
      const a = tri[k], b = tri[(k + 1) % 3];
      if (a === b) continue;
      const key = Math.min(a, b) * n + Math.max(a, b);
      balance.set(key, (balance.get(key) || 0) + (a < b ? 1 : -1));
    }
    parent[root(tri[1])] = root(tri[0]);
    parent[root(tri[2])] = root(tri[0]);
    triangles.push(tri);
  }
  for (const count of balance.values()) if (count !== 0) return false;
  const volume = new Map();
  for (const [a, b, c] of triangles) {
    const [p, q, r] = [points[a], points[b], points[c]];
    const v = (p[0] * (q[1] * r[2] - q[2] * r[1]) + p[1] * (q[2] * r[0] - q[0] * r[2]) + p[2] * (q[0] * r[1] - q[1] * r[0])) / 6;
    volume.set(root(a), (volume.get(root(a)) || 0) + v);
  }
  return [...volume.values()].every(v => v > 1e-12);
}

test('manifest parts count exactly the exported mesh nodes per shop slot and item', () => {
  for (const dir of HYGIENE_DIRS) {
    const manifest = JSON.parse(readFileSync(new URL(`../${dir}/manifest.json`, import.meta.url)));
    const counts = {};
    for (const node of hygieneGlb(dir).nodes.filter(node => node.mesh !== undefined)) {
      const key = `${node.extras?.shop_slot}:${node.extras?.shop_id}`;
      counts[key] = (counts[key] || 0) + 1;
    }
    assert.deepEqual(manifest.parts, counts, dir);
  }
});

test('the catalogue ships no empty piece', () => {
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    for (const node of gltf.nodes) {
      assert.ok(node.mesh !== undefined || node.children?.length || node.camera !== undefined, `${dir}: empty node ${node.name}`);
    }
    for (const mesh of gltf.meshes) {
      assert.ok(mesh.primitives.length > 0, `${dir}: mesh without primitive ${mesh.name}`);
      for (const primitive of mesh.primitives) {
        assert.ok(gltf.accessors[primitive.indices ?? primitive.attributes.POSITION].count > 0, `${dir}: empty primitive in ${mesh.name}`);
      }
    }
  }
});

test('images and (image, sampler) textures are stored once, RGBA only where alpha is read', () => {
  const colourSlots = new Set(['pbrMetallicRoughness.metallicRoughnessTexture', 'normalTexture', 'occlusionTexture', 'emissiveTexture']);
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    const digests = gltf.images.map(image => createHash('sha256').update(viewBytes(gltf, image.bufferView)).digest('hex'));
    assert.equal(new Set(digests).size, digests.length, `${dir}: the same image is embedded twice`);
    const pairs = gltf.textures.map(texture => `${texture.source}:${texture.sampler}`);
    assert.equal(new Set(pairs).size, pairs.length, `${dir}: duplicate (image, sampler) texture`);
    const alphaRead = new Set();
    for (const material of gltf.materials) {
      for (const [slot, ref] of textureRefs(material)) {
        const opaque = (material.alphaMode || 'OPAQUE') === 'OPAQUE';
        if (colourSlots.has(slot) || (slot === 'pbrMetallicRoughness.baseColorTexture' && opaque)) continue;
        alphaRead.add(gltf.textures[ref.index].source);
      }
    }
    gltf.images.forEach((image, index) => {
      const data = viewBytes(gltf, image.bufferView);
      if (image.mimeType === 'image/png' && data.readUInt8(25) === 6) {
        assert.ok(alphaRead.has(index), `${dir}: ${image.name} ships an alpha channel no material reads`);
      }
    });
  }
});

test('material names are unique and every texture reads a UV set the primitive has', () => {
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    const names = gltf.materials.map(material => material.name);
    assert.deepEqual(names.filter((name, index) => names.indexOf(name) !== index), [], `${dir}: duplicate material names`);
    for (const mesh of gltf.meshes) {
      for (const primitive of mesh.primitives) {
        for (const [slot, ref] of textureRefs(gltf.materials[primitive.material])) {
          assert.ok(primitive.attributes[`TEXCOORD_${ref.texCoord ?? 0}`] !== undefined, `${dir}: ${mesh.name} ${slot} has no UV set`);
        }
      }
    }
  }
});

test('single-sided materials only cover closed, outward-facing shells', () => {
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    const single = new Set(gltf.materials.flatMap((material, index) => material.doubleSided ? [] : [index]));
    assert.ok(single.size > 0, `${dir}: every material is still double-sided`);
    for (const mesh of gltf.meshes) {
      for (const primitive of mesh.primitives) {
        if (single.has(primitive.material)) {
          assert.ok(closedOutward(gltf, primitive), `${dir}: ${mesh.name} is open but drawn with single-sided ${gltf.materials[primitive.material].name}`);
        }
      }
    }
    for (const material of gltf.materials.filter(material => material.name.startsWith('Hair /') || material.alphaMode === 'BLEND')) {
      assert.equal(material.doubleSided, true, `${dir}: ${material.name}`);
    }
  }
});

test('the Bard sash is one baldric from the hip over the right shoulder and down the back', () => {
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    for (const persona of ['male', 'female']) {
      const sashes = [];
      worldMeshes(gltf, (node, primitive, world, data) => {
        if (data.shop_id === 'bard' && data.fit_persona === persona && node.name.includes('sash')) {
          sashes.push(positions(gltf, gltf.accessors[primitive.attributes.POSITION], world));
        }
      });
      assert.equal(sashes.length, 1, `${dir} ${persona}: one continuous sash`);
      const points = sashes[0];
      const top = points.reduce((best, p) => (p.y > best.y ? p : best));
      assert.ok(top.y > 1.40 && top.x < -.05, `${dir} ${persona}: the sash crosses the right shoulder (${top.toArray()})`);
      assert.ok(points.some(p => p.z > .08) && points.some(p => p.z < -.06), `${dir} ${persona}: front and back`);
      assert.ok(Math.min(...points.map(p => p.y)) < 1.05, `${dir} ${persona}: both ends tucked under the belt`);
    }
  }
});

test('covered haircuts stay inside the hat opening from the lowest hat edge up', () => {
  // headwear.py: template opening and TUCK_TOP / TUCK_MARGIN.
  const rx = .118, ry = .143, cy = -.012, top = 1.684, margin = .006;
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    // Locks drawn on the fitted head (swept temple locks) carry no matrix of
    // their own; every piece of a persona shares the same hat-seat fit.
    const fits = {};
    for (const node of gltf.nodes) {
      if (node.extras?.template_to_character && node.extras.shop_slot === 'hair') fits[node.extras.fit_persona] = node.extras.template_to_character;
    }
    worldMeshes(gltf, (node, primitive, world, data) => {
      if (data.shop_slot !== 'hair' || data.hat_fit !== 'covered') return;
      const inverse = new Matrix4().fromArray(data.template_to_character || fits[data.fit_persona]).invert();
      if (cornersBox(gltf, primitive, inverse.clone().multiply(world)).max[1] < top) return;
      for (const point of positions(gltf, gltf.accessors[primitive.attributes.POSITION], world)) {
        point.applyMatrix4(inverse);
        if (point.y < top) continue;
        const dx = point.x, dy = -point.z - cy;
        const angle = Math.atan2(dy, dx);
        const limit = 1 / Math.hypot(Math.cos(angle) / rx, Math.sin(angle) / ry) - margin;
        assert.ok(Math.hypot(dx, dy) <= limit + .0005, `${dir}: ${node.name} leaves the hat opening at ${point.toArray()}`);
      }
    });
  }
});

test('the explorer goggles bridge stays in front of every fringe it is worn over', () => {
  for (const dir of HYGIENE_DIRS) {
    const gltf = hygieneGlb(dir);
    for (const persona of ['male', 'female']) {
      const strap = [], hair = new Map();
      worldMeshes(gltf, (node, primitive, world, data) => {
        if (data.fit_persona !== persona) return;
        const box = cornersBox(gltf, primitive, world);
        if (box.max[2] < 0 || box.min[0] > .015 || box.max[0] < -.015 || box.max[1] < 1.6 || box.min[1] > 1.75) return;
        const points = () => positions(gltf, gltf.accessors[primitive.attributes.POSITION], world);
        if (data.shop_id === 'explorer-cap' && node.name.includes('leather goggle strap')) {
          strap.push(...points().filter(p => Math.abs(p.x) < .015 && p.z > 0));
        } else if (data.shop_slot === 'hair' && (data.ear_fit ?? 'human') === 'human') {
          const key = `${data.shop_id}/${data.hat_fit ?? 'open'}`;
          hair.set(key, [...(hair.get(key) || []), ...points().filter(p => Math.abs(p.x) < .015 && p.z > 0)]);
        }
      });
      assert.ok(strap.length > 0, `${dir} ${persona}: nose strap`);
      const low = Math.min(...strap.map(p => p.y)) - .004, high = Math.max(...strap.map(p => p.y)) + .004;
      const back = Math.min(...strap.map(p => p.z));
      for (const [key, points] of hair) {
        const front = Math.max(-Infinity, ...points.filter(p => p.y > low && p.y < high).map(p => p.z));
        assert.ok(front < back, `${dir} ${persona} ${key}: hair ${(front - back) * 1000} mm in front of the nose strap`);
      }
    }
  }
});

// Triangle budget (tools/blender/triangle_budget.py). The live catalogue by
// default; TRIANGLE_BUDGET_DIRS (comma-separated) points it at review builds.
const BUDGET_DIRS = (process.env.TRIANGLE_BUDGET_DIRS || 'assets/character-stylized')
  .split(',').map(dir => dir.trim()).filter(Boolean);

test('every default look and the human ears stay within the triangle budget', () => {
  for (const dir of BUDGET_DIRS) {
    const gltf = readGlb(`../${dir}/catalogue.glb`);
    const parts = gltf.nodes.filter(node => node.mesh !== undefined).map(node => ({
      data: node.extras,
      triangles: gltf.meshes[node.mesh].primitives.reduce((sum, primitive) => sum + gltf.accessors[primitive.indices].count / 3, 0)
    }));
    // Every outfit on both heroes with their default haircut, arm hanging,
    // levelled for a staff and raised for a blade.
    let heaviest = 0;
    for (const persona of ['male', 'female']) {
      for (const outfit of getShopItems('outfit')) {
        for (const weapon of ['no-weapon', 'wooden-staff', 'medieval-sword']) {
          const look = { ...DEFAULT_LOOK, persona, skin: outfit.id, weapon, accessory: 'no-accessory', hair: persona === 'female' ? 'long' : 'short' };
          heaviest = Math.max(heaviest, parts.filter(part => visiblePart(part.data, look)).reduce((sum, part) => sum + part.triangles, 0));
        }
      }
    }
    assert.ok(heaviest <= 380000, `${dir}: heaviest look has ${heaviest} triangles`);
    for (const persona of ['male', 'female']) {
      const ears = parts.filter(part => part.data.part === 'ears' && part.data.ear_style === 'human' && part.data.fit_persona === persona);
      assert.equal(ears.length, 1, `${dir} ${persona}`);
      assert.ok(ears[0].triangles <= 4500, `${dir} ${persona}: human ears have ${ears[0].triangles} triangles`);
    }
  }
});
