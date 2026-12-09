import assert from "node:assert/strict";
import test from "node:test";
import {
  addPupil,
  addClass,
  addRule,
  awardMoney,
  awardXp,
  canBuyItem,
  changeHp,
  changeHpMany,
  clearSelection,
  createClass,
  createInitialState,
  getCurrentClass,
  getNextReward,
  getPupilById,
  getRewardsForLevel,
  getRewardsBetween,
  getRules,
  getShopItem,
  getShopItems,
  getUnlockedSkins,
  importState,
  isEliminated,
  isItemOwned,
  normalizeState,
  purchaseItem,
  removeRule,
  renamePupil,
  restoreHpAll,
  selectAllInClass,
  setRule,
  setSelectMode,
  toggleSelection,
  toggleClassSelection,
  updateCosmetics,
  xpNeededForLevel
} from "../src/domain.mjs";
import { isStateDocument } from "../src/state-schema.mjs";

test("malformed imports are rejected instead of crashing or duplicating identities", () => {
  for (const classes of [[null], [{ id: "a", pupils: [null] }], [{ id: "a", pupils: [] }, { id: "a", pupils: [] }], [{ id: "a", pupils: [{ id: "same" }, { id: "same" }] }]]) {
    assert.throws(() => importState(JSON.stringify({ classes })), /backup|classes/i);
  }
  const empty = normalizeState({ classes: [] });
  assert.equal(empty.classes.length, 0);
  assert.equal(empty.activeClassId, null);
  assert.equal(importState(JSON.stringify({ classes: [] })).classes.length, 0);
});

test("imported counters stay valid and cannot create an unbounded heart row", () => {
  const raw = createInitialState();
  Object.assign(raw.classes[0].pupils[0], { level: 0, maxHp: 1e9, hp: 1e9, xp: 1e100, money: 1e100 });
  const pupil = normalizeState(raw).classes[0].pupils[0];
  assert.equal(pupil.level, 1);
  assert.equal(pupil.maxHp, 100);
  assert.equal(pupil.hp, 100);
  assert.equal(pupil.xp, 0);
  assert.equal(pupil.money, 0);
});

test("large XP awards use bounded work and preserve the progression formula", () => {
  const state = createInitialState();
  const old = getCurrentClass(state).pupils[0];
  const next = getPupilById(awardXp(state, [old.id], 1e12), old.id);
  const gained = next.level - old.level;
  const spent = gained * xpNeededForLevel(old.level) + 100 * gained * (gained - 1);
  assert.equal(next.xp + spent, old.xp + 1e12);
  assert.ok(next.xp >= 0 && next.xp < xpNeededForLevel(next.level));
  assert.ok(getRewardsBetween(1, next.level).length < 100);
  assert.equal(awardXp(state, [old.id], 1e100), state);
});

test("missing targets and zero-value fractional awards do not create phantom activity", () => {
  const state = createInitialState();
  assert.equal(awardXp(state, ["missing"], 10), state);
  assert.equal(awardMoney(state, ["missing"], 10), state);
  assert.equal(changeHp(state, "missing", -1), state);
  assert.equal(changeHpMany(state, ["missing"], -1), state);
  assert.equal(awardMoney(state, [state.classes[0].pupils[0].id], .5), state);
  assert.equal(toggleSelection(state, "missing"), state);
});

test("creates the two documented classes", () => {
  const state = createInitialState();
  assert.deepEqual(state.classes.map((classroom) => classroom.name), ["7P", "8P"]);
});

test("adds a pupil with level 1 and 5 HP", () => {
  const state = addPupil(createInitialState(), "7p", { name: " Zoé " });
  const pupil = getCurrentClass(state).pupils.at(-1);
  assert.equal(pupil.name, "Zoé");
  assert.equal(pupil.level, 1);
  assert.equal(pupil.hp, 5);
});

test("a girl defaults to long hair and keeps her skin tone", () => {
  const state = addPupil(createInitialState(), "7p", { name: "Zoé", gender: "girl", skinTone: "brown" });
  const pupil = getCurrentClass(state).pupils.at(-1);
  assert.equal(pupil.gender, "girl");
  assert.equal(pupil.skinTone, "brown");
  assert.equal(pupil.hair, "long");
  assert.equal(pupil.face, "smile");
});

test("a new class can be created with a name and its first students", () => {
  let state = createInitialState({ samples: false });
  const before = state.classes.length;
  state = createClass(state, { name: "  9P  ", students: ["Zoé", "Max", "   "] });
  const created = state.classes.at(-1);
  assert.equal(state.classes.length, before + 1);
  assert.equal(created.name, "9P");
  assert.equal(state.activeClassId, created.id);
  assert.deepEqual(created.pupils.map((pupil) => pupil.name), ["Zoé", "Max"]);
  assert.deepEqual(createClass(state, { name: "   " }), state);
});

test("the shared haircuts ship with Bald, the Braid, the Bun and the Ponytail", () => {
  assert.deepEqual(getShopItems("hair").map((item) => item.id), [
    "short", "long", "medium-cut", "bald", "curly", "spiky", "bun", "ponytail"
  ]);
  assert.equal(getShopItem("short").price, 0);
  assert.equal(getShopItem("long").price, 0);
  assert.equal(getShopItem("medium-cut").minLevel, 3);
  assert.equal(getShopItem("medium-cut").price, 30);
  assert.equal(getShopItem("bald").minLevel, 2);
  assert.equal(getShopItem("bald").price, 20);
  assert.equal(getShopItem("curly").minLevel, 3);
  assert.equal(getShopItem("curly").price, 30);
  assert.equal(getShopItem("spiky").minLevel, 6);
  assert.equal(getShopItem("spiky").price, 50);
  assert.equal(getShopItem("bun").minLevel, 6);
  assert.equal(getShopItem("bun").price, 50);
  assert.equal(getShopItem("ponytail").minLevel, 6);
  assert.equal(getShopItem("ponytail").price, 55);
  // Twin Braids, Long Braid and Royal Hair are withdrawn (their price is refunded).
  for (const id of ["pigtails", "long-braid", "royal-hair"]) assert.equal(getShopItem(id), null, id);
  assert.equal(getShopItem("braided"), null);
  assert.equal(getShopItem("wink"), null);
  assert.equal(getShopItem("sunglasses")?.type, "accessory");
  assert.equal(getShopItem("explorer-cap")?.type, "accessory");
  assert.equal(getShopItem("celestial-crown"), null);
  assert.equal(getShopItem("evil"), null);
  assert.equal(getShopItem("story-keeper")?.name, "Warrior");
  assert.equal(getShopItem("scholar-virtuoso")?.name, "Star");
});

test("shop item names use simple English for 7P and 8P pupils", () => {
  const names = {
    "gold-crown": "King's Crown",
    "explorer-cap": "Goggles",
    "wizard-hat": "Wizard Hat",
    "steel-helm": "Helmet",
    "classy-hat": "Classy Hat",
    "santa-hat": "Santa Hat",
    "straw-hat": "Straw Hat",
    short: "Short Hair",
    long: "Long Hair",
    "medium-cut": "Medium Cut",
    bald: "Bald",
    curly: "Braid",
    spiky: "Spiky Hair",
    bun: "Bun",
    ponytail: "Ponytail"
  };

  for (const [id, name] of Object.entries(names)) {
    assert.equal(getShopItem(id)?.name, name);
  }

  for (const removedId of [
    "shadow-hood", "winged-circlet", "star-cowl",
    "astral-scepter", "wisdom-relic", "flowing", "celestial-hair", "monk-cut", "buzz-cut", "grin",
    "smile", "wink", "cool", "evil", "star-eyes", "transcendent",
    "braided", "straight-short",
    "star-shield", "dual-daggers", "pencil-sword", "word-wand", "swords-and-shield",
    "golden-skin", "red-skin", "green-skin", "blue-skin"
  ]) {
    assert.equal(getShopItem(removedId), null);
  }
});

test("XP progression levels up and restores HP", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = changeHp(state, pupilId, -3);
  state = awardXp(state, [pupilId], xpNeededForLevel(1), "test");
  const pupil = getPupilById(state, pupilId);
  assert.equal(pupil.level, 2);
  assert.equal(pupil.hp, 5);
  assert.equal(pupil.xp, 0);
});

test("HP cannot go below zero and zero means eliminated", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = changeHp(state, pupilId, -99);
  const pupil = getPupilById(state, pupilId);
  assert.equal(pupil.hp, 0);
  assert.equal(isEliminated(pupil), true);
});

test("locked skins cannot be selected before their level", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = updateCosmetics(state, pupilId, { outfit: "grammar-mage" });
  assert.equal(getPupilById(state, pupilId).skin, "starter");
  assert.equal(getUnlockedSkins(1).some((skin) => skin.id === "grammar-mage"), false);
});

test("renames a pupil and ignores empty names", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = renamePupil(state, pupilId, "  Zoé  ");
  assert.equal(getPupilById(state, pupilId).name, "Zoé");
  state = renamePupil(state, pupilId, "   ");
  assert.equal(getPupilById(state, pupilId).name, "Zoé");
});

test("restores full HP to the whole class", () => {
  let state = createInitialState();
  const classroom = getCurrentClass(state);
  const pupilId = classroom.pupils[0].id;
  state = changeHp(state, pupilId, -99);
  assert.equal(isEliminated(getPupilById(state, pupilId)), true);
  state = restoreHpAll(state, classroom.id);
  assert.equal(getPupilById(state, pupilId).hp, 5);
  assert.equal(getPupilById(state, pupilId).hp, getPupilById(state, pupilId).maxHp);
});

test("imports valid JSON state and rejects invalid input", () => {
  const state = createInitialState();
  const imported = importState(JSON.stringify(state));
  assert.deepEqual(imported.classes.map((classroom) => classroom.name), ["7P", "8P"]);

  assert.throws(() => importState("{not json"), /JSON/);
  assert.throws(() => importState("{}"), /backup/i);
});

test("later levels unlock the top outfit", () => {
  const state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  const leveled = awardXp(state, [pupilId], xpNeededForLevel(1) + xpNeededForLevel(2) + xpNeededForLevel(3) + xpNeededForLevel(4), "grind");
  const pupil = getPupilById(leveled, pupilId);
  assert.ok(pupil.level >= 5);
  assert.ok(getUnlockedSkins(pupil.level).some((skin) => skin.id === "story-keeper"));
});

test("money buys an eligible shop item and equip it", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = awardXp(state, [pupilId], xpNeededForLevel(1), "level up");
  state = awardMoney(state, [pupilId], 20, "reward");
  const pupil = getPupilById(state, pupilId);
  const item = getShopItem("explorer-cap");
  assert.equal(canBuyItem(pupil, item), true);
  state = purchaseItem(state, pupilId, item.id);
  const upgraded = getPupilById(state, pupilId);
  assert.equal(upgraded.money, 5);
  assert.equal(upgraded.accessory, "explorer-cap");
  assert.equal(isItemOwned(upgraded, "explorer-cap"), true);
});

test("rewards for a level list unlocks and always mention HP restored above level 1", () => {
  assert.deepEqual(getRewardsForLevel(1).includes("HP restored"), false);
  const level2Rewards = getRewardsForLevel(2);
  assert.ok(level2Rewards.includes("HP restored"));
  assert.ok(level2Rewards.includes("Ranger"));
  assert.ok(level2Rewards.includes("Pupil title"));
});

test("next reward finds the closest upcoming unlock and stops at the top", () => {
  const next = getNextReward(1);
  assert.equal(next.level, 2);
  assert.equal(getNextReward(10).level, 11);
  assert.equal(getNextReward(13).level, 15);
  assert.equal(getNextReward(15), null);
  const nextAt5 = getNextReward(5);
  assert.equal(nextAt5.level, 6);
});

test("shop covers all categories with regular level unlocks up to level 10", () => {
  for (const cat of ["outfit", "hat", "title"]) {
    const items = getShopItems(cat);
    assert.ok(items.length > 0);
    assert.ok(items.some((item) => item.minLevel >= 6));
  }
  // Faces are withdrawn. Blades (right hand) and shields (left arm) climb to
  // level 10. Hair unlocks run up to the level-6 Spiky and Bun; skin tones
  // stop at the first unlocks.
  assert.deepEqual(getShopItems("weapon").map((item) => item.id), ["no-weapon", "templar-dagger", "battle-axe", "medieval-sword", "lore-lantern", "spell-grimoire", "metal-wand", "hunting-bow", "japanese-blade", "war-hammer", "wooden-staff", "knight-spear", "royal-scepter", "epic-sword"]);
  assert.deepEqual(getShopItems("shield").map((item) => item.id), [
    "no-shield", "wooden-shield", "stop-shield", "knight-shield", "police-shield",
    "dragon-shield", "roman-shield", "viking-shield", "hero-shield", "american-shield", "crystal-shield"
  ]);
  assert.deepEqual(getShopItems("shoes").map((item) => item.id), ["classic-shoes", "leather-boots", "flip-flops", "adventurer-boots", "gladiator-sandals", "sneakers", "rain-boots", "dress-shoes", "cowboy-boots"]);
  assert.deepEqual(getShopItems("hair").map((item) => item.id), ["short", "long", "medium-cut", "bald", "curly", "spiky", "bun", "ponytail"]);
  assert.equal(getShopItems("tone").length, 5);
});

test("items and titles follow their intended progression", () => {
  assert.deepEqual(getShopItems("weapon").map((item) => item.id), ["no-weapon", "templar-dagger", "battle-axe", "medieval-sword", "lore-lantern", "spell-grimoire", "metal-wand", "hunting-bow", "japanese-blade", "war-hammer", "wooden-staff", "knight-spear", "royal-scepter", "epic-sword"]);
  for (const [itemId, minLevel, price] of [["lore-lantern", 5, 50], ["battle-axe", 4, 40], ["spell-grimoire", 5, 50], ["hunting-bow", 6, 65],
    ["war-hammer", 7, 80], ["knight-spear", 8, 95], ["royal-scepter", 10, 110]]) {
    assert.equal(getShopItem(itemId).minLevel, minLevel, itemId);
    assert.equal(getShopItem(itemId).price, price, itemId);
  }
  // Epic Sword is the dearest, highest-level blade; shields progress up to Crystal Shield at level 13.
  const blades = getShopItems("weapon");
  assert.equal(Math.max(...blades.map((item) => item.price)), getShopItem("epic-sword").price);
  assert.equal(getShopItem("epic-sword").minLevel, 10);
  assert.deepEqual(getShopItems("shield").map((item) => [item.id, item.minLevel, item.price]), [
    ["no-shield", 1, 0], ["wooden-shield", 2, 20], ["stop-shield", 3, 30], ["knight-shield", 4, 50],
    ["police-shield", 5, 50], ["dragon-shield", 7, 50], ["roman-shield", 8, 50], ["viking-shield", 9, 70],
    ["hero-shield", 10, 100], ["american-shield", 12, 100], ["crystal-shield", 13, 150]
  ]);
  // Levels never go down along a list. Blades and shields never get cheaper
  // either (two may share a tier: the Lantern and the Magic Book both cost 50
  // at level 5); shoes are priced one by one.
  for (const list of [blades, getShopItems("shield"), getShopItems("shoes"), getShopItems("outfit"), getShopItems("title")]) {
    for (let i = 1; i < list.length; i += 1) assert.ok(list[i].minLevel >= list[i - 1].minLevel, list[i].id);
  }
  for (const list of [blades, getShopItems("shield")]) {
    for (let i = 1; i < list.length; i += 1) assert.ok(list[i].price >= list[i - 1].price, list[i].id);
  }
  // Classic Shoes stay the free default; the paid pairs run from level 3 to level 10.
  assert.deepEqual(getShopItems("shoes").map((item) => [item.id, item.minLevel, item.price]), [
    ["classic-shoes", 1, 0], ["leather-boots", 3, 30], ["flip-flops", 5, 30], ["adventurer-boots", 5, 50],
    ["gladiator-sandals", 6, 60], ["sneakers", 7, 50], ["rain-boots", 8, 60], ["dress-shoes", 8, 80],
    ["cowboy-boots", 10, 100]
  ]);
  // Classy Dress is withdrawn (its price is refunded).
  assert.equal(getShopItem("classy-dress"), null);
  assert.deepEqual(getShopItems("outfit").map((item) => [item.id, item.minLevel, item.price]), [
    ["starter", 1, 0], ["bard", 1, 10], ["vocab-ranger", 2, 20], ["grammar-mage", 3, 35], ["scholar", 3, 45],
    ["story-keeper", 5, 50], ["pirate", 5, 60], ["druid", 6, 50], ["cartographer", 6, 50],
    ["black-mage", 7, 60], ["alchemist", 7, 60], ["honor-knight", 7, 70], ["healer", 8, 70], ["viking", 8, 70],
    ["soccer-kit", 9, 100], ["tuxedo", 10, 100], ["horse-keeper", 10, 100], ["grand-archmage", 11, 100],
    ["samurai", 12, 100], ["realm-sovereign", 15, 150]
  ]);
  assert.equal(getShopItem("soccer-kit").coversLegs, true);
  assert.equal(getShopItem("realm-sovereign").minLevel, 15);
  assert.equal(getShopItem("realm-sovereign").price, 150);
  assert.equal(getShopItem("realm-sovereign").name, "King of Class Odyssey");
  assert.equal(getShopItem("pirate-eyepatch").minLevel, 5);
  assert.equal(getShopItem("pirate-eyepatch").price, 35);
  assert.deepEqual(
    getShopItems("title").map((item) => [item.name, item.minLevel, item.price]),
    [["Rookie", 1, 0], ["Pupil", 2, 20], ["Explorer", 3, 30], ["Star", 4, 45], ["Champion", 5, 55],
      ["Leader", 6, 65], ["King", 10, 80], ["Master", 12, 100], ["Legend", 15, 150]]
  );
});

test("tattoo and golden skins are withdrawn with the paused cosmetics", () => {
  for (const itemId of ["tattooed-skin", "yakuza-tattoos", "golden-skin"]) {
    assert.equal(getShopItem(itemId), null);
  }
  assert.deepEqual(getShopItems("tone").map((item) => item.id), ["light", "medium", "tan", "brown", "dark"]);
});

test("hair colors unlock at the requested levels and keep the haircut through purchases and saves", () => {
  for (const [itemId, minLevel, price] of [
    ["blond-hair", 3, 30], ["black-hair", 3, 30], ["white-hair", 3, 30],
    ["red-hair", 5, 50], ["green-hair", 5, 50], ["blue-hair", 5, 50]
  ]) {
    let state = createInitialState();
    const pupilId = getCurrentClass(state).pupils[1].id;
    const item = getShopItem(itemId);
    assert.equal(item.type, "hairColor");
    assert.equal(item.minLevel, minLevel);
    assert.equal(item.price, price);
    state = awardMoney(state, [pupilId], price, "reward");
    for (let level = 1; level < minLevel - 1; level++) {
      state = awardXp(state, [pupilId], xpNeededForLevel(level), "level up");
    }
    assert.equal(purchaseItem(state, pupilId, itemId), state);
    state = updateCosmetics(state, pupilId, { hairColor: itemId });
    assert.equal(getPupilById(state, pupilId).hairColor, "brown-hair");
    state = awardXp(state, [pupilId], xpNeededForLevel(minLevel - 1), "level up");
    assert.equal(canBuyItem({ ...getPupilById(state, pupilId), money: price - 1 }, item), false);
    state = purchaseItem(state, pupilId, itemId);
    state = importState(JSON.stringify(state));
    const pupil = getPupilById(state, pupilId);
    assert.equal(pupil.hair, "long");
    assert.equal(pupil.hairColor, itemId);
    assert.equal(pupil.money, 0);
    assert.equal(isItemOwned(pupil, itemId), true);
    state = updateCosmetics(state, pupilId, { hairColor: "brown-hair", hair: "short" });
    state = updateCosmetics(state, pupilId, { hairColor: itemId });
    assert.equal(getPupilById(state, pupilId).hair, "short");
    assert.equal(getPupilById(state, pupilId).hairColor, itemId);
    assert.equal(getPupilById(state, pupilId).money, 0);
  }
});

test("old saves fall back from removed cosmetics and missing or invalid hair colors", () => {
  for (const gender of ["boy", "girl"]) {
    for (const [hair, skinTone] of [["monk-cut", "red-skin"], ["straight-short", "green-skin"], ["buzz-cut", "blue-skin"]]) {
      const state = createInitialState();
      const pupil = getCurrentClass(state).pupils[0];
      Object.assign(pupil, { gender, hair, skinTone, face: "grin", ownedItems: [hair, skinTone, "grin"] });
      delete pupil.hairColor;
      const normalized = getPupilById(normalizeState(state), pupil.id);
      assert.equal(normalized.hair, gender === "girl" ? "long" : "short");
      assert.equal(normalized.face, "smile");
      assert.equal(normalized.skinTone, "light");
      assert.equal(normalized.hairColor, "brown-hair");
      assert.equal(isItemOwned(normalized, hair), false);
      assert.equal(isItemOwned(normalized, "grin"), false);
      assert.equal(isItemOwned(normalized, skinTone), false);
      assert.equal(isItemOwned(normalized, "brown-hair"), true);
      pupil.hairColor = "unknown-color";
      assert.equal(getPupilById(normalizeState(state), pupil.id).hairColor, "brown-hair");
    }
  }
});

test("the custom category is withdrawn and no bespoke item remains", () => {
  assert.equal(getShopItem("custom-bespoke"), null);
  assert.deepEqual(getShopItems("bespoke"), []);
});

test("eye colours unlock at the requested levels and keep the haircut through purchases and saves", () => {
  assert.deepEqual(getShopItems("eyeColor").map((item) => item.id), ["brown-eyes", "green-eyes", "blue-eyes", "red-eyes", "violet-eyes"]);
  for (const [itemId, minLevel, price] of [
    ["green-eyes", 3, 30], ["blue-eyes", 4, 30], ["red-eyes", 6, 50], ["violet-eyes", 8, 50]
  ]) {
    let state = createInitialState();
    const pupilId = getCurrentClass(state).pupils[1].id;
    const item = getShopItem(itemId);
    assert.equal(item.type, "eyeColor");
    assert.equal(item.minLevel, minLevel);
    assert.equal(item.price, price);
    state = awardMoney(state, [pupilId], price, "reward");
    for (let level = 1; level < minLevel - 1; level++) {
      state = awardXp(state, [pupilId], xpNeededForLevel(level), "level up");
    }
    assert.equal(purchaseItem(state, pupilId, itemId), state);
    state = updateCosmetics(state, pupilId, { eyeColor: itemId });
    assert.equal(getPupilById(state, pupilId).eyeColor, "brown-eyes");
    state = awardXp(state, [pupilId], xpNeededForLevel(minLevel - 1), "level up");
    assert.equal(canBuyItem({ ...getPupilById(state, pupilId), money: price - 1 }, item), false);
    state = purchaseItem(state, pupilId, itemId);
    state = importState(JSON.stringify(state));
    const pupil = getPupilById(state, pupilId);
    assert.equal(pupil.eyeColor, itemId);
    assert.equal(pupil.hair, "long");
    assert.equal(isItemOwned(pupil, itemId), true);
  }
});

test("brown is the default eye colour and old saves fall back to it", () => {
  const state = createInitialState();
  const pupil = getCurrentClass(state).pupils[0];
  assert.equal(pupil.eyeColor, "brown-eyes");
  assert.equal(isItemOwned(pupil, "brown-eyes"), true);
  pupil.eyeColor = "unknown-eyes";
  assert.equal(getPupilById(normalizeState(state), pupil.id).eyeColor, "brown-eyes");
});

test("hats unlock in order up to the level-12 Straw Hat", () => {
  assert.deepEqual(getShopItems("hat").map((item) => [item.id, item.minLevel, item.price]), [
    ["no-hat", 1, 0], ["feather-beret", 2, 20], ["wizard-hat", 3, 30], ["santa-hat", 5, 30],
    ["classy-hat", 5, 55], ["steel-helm", 7, 75], ["gold-crown", 10, 100], ["straw-hat", 12, 85]
  ]);
  for (const [itemId, minLevel, price] of [["explorer-cap", 1, 15], ["sunglasses", 2, 25]]) {
    assert.equal(getShopItem(itemId).minLevel, minLevel);
    assert.equal(getShopItem(itemId).price, price);
  }
});

test("old saves move eyewear to the accessory slot and the Royal Crown to the King's Crown", () => {
  const state = createInitialState();
  const [goggles, royal, both] = getCurrentClass(state).pupils;
  Object.assign(goggles, { hat: "explorer-cap", ownedItems: [...goggles.ownedItems, "explorer-cap"] });
  Object.assign(royal, { hat: "celestial-crown", ownedItems: [...royal.ownedItems, "celestial-crown"] });
  Object.assign(both, { hat: "sunglasses", accessory: "elf-ears", ownedItems: [...both.ownedItems, "sunglasses", "elf-ears"] });
  const next = normalizeState(state);
  const migrated = (id) => getPupilById(next, id);
  assert.equal(migrated(goggles.id).hat, "no-hat");
  assert.equal(migrated(goggles.id).accessory, "explorer-cap");
  assert.equal(migrated(royal.id).hat, "gold-crown");
  assert.equal(isItemOwned(migrated(royal.id), "gold-crown"), true);
  assert.equal(migrated(royal.id).ownedItems.includes("celestial-crown"), false);
  assert.equal(migrated(both.id).hat, "no-hat");
  assert.equal(migrated(both.id).accessory, "elf-ears");
  assert.equal(isItemOwned(migrated(both.id), "sunglasses"), true);
});

test("elf ears unlock at their level, persist, and old saves keep human ears", () => {
  assert.deepEqual(getShopItems("accessory").map((item) => item.id), ["no-accessory", "explorer-cap", "sunglasses", "elf-ears", "pirate-eyepatch"]);
  for (const [itemId, minLevel, price] of [["elf-ears", 4, 30]]) {
    let state = createInitialState();
    const pupilId = getCurrentClass(state).pupils[0].id;
    const item = getShopItem(itemId);
    assert.equal(item.minLevel, minLevel);
    assert.equal(item.price, price);
    state = awardMoney(state, [pupilId], price, "reward");
    for (let level = 1; level < minLevel - 1; level++) {
      state = awardXp(state, [pupilId], xpNeededForLevel(level), "level up");
    }
    assert.equal(purchaseItem(state, pupilId, itemId), state);
    state = awardXp(state, [pupilId], xpNeededForLevel(minLevel - 1), "level up");
    state = importState(JSON.stringify(purchaseItem(state, pupilId, itemId)));
    assert.equal(getPupilById(state, pupilId).accessory, itemId);
    state = updateCosmetics(state, pupilId, { accessory: "no-accessory" });
    assert.equal(getPupilById(state, pupilId).accessory, "no-accessory");
  }
  const state = createInitialState();
  const pupil = getCurrentClass(state).pupils[0];
  assert.equal(pupil.accessory, "no-accessory");
  pupil.accessory = "elf-ears";
  assert.equal(getPupilById(normalizeState(state), pupil.id).accessory, "elf-ears");
  pupil.ownedItems = pupil.ownedItems.filter((id) => id !== "elf-ears");
  delete pupil.accessory;
  assert.equal(getPupilById(normalizeState(state), pupil.id).accessory, "no-accessory");
});

test("withdrawn items leave the inventory and are refunded once", () => {
  const state = createInitialState();
  const pupil = getCurrentClass(state).pupils[0];
  Object.assign(pupil, { money: 10, skin: "suit", accessory: "pierced-ears",
    ownedItems: [...pupil.ownedItems, "suit", "pierced-ears", "pierced-ears", "evening-gown"] });
  const once = getPupilById(normalizeState(state), pupil.id);
  assert.equal(once.money, 10 + 75 + 50 + 115);
  assert.equal(once.skin, "starter");
  assert.equal(once.accessory, "no-accessory");
  for (const id of ["suit", "pierced-ears", "evening-gown", "royal-heir"]) {
    assert.equal(getShopItem(id), null);
    assert.equal(once.ownedItems.includes(id), false);
  }
  const again = getPupilById(normalizeState(normalizeState(state)), pupil.id);
  assert.equal(again.money, once.money);
});

test("the Classy Dress and the braided cuts are refunded and taken off", () => {
  const state = createInitialState();
  const pupil = getCurrentClass(state).pupils[0];
  Object.assign(pupil, { money: 5, skin: "classy-dress", hair: "royal-hair",
    ownedItems: [...pupil.ownedItems, "classy-dress", "pigtails", "long-braid", "royal-hair"] });
  const once = getPupilById(normalizeState(state), pupil.id);
  assert.equal(once.money, 5 + 55 + 65 + 75 + 90);
  assert.equal(once.skin, "starter");
  assert.equal(getShopItem(once.hair)?.type, "hair");
  for (const id of ["classy-dress", "pigtails", "long-braid", "royal-hair"]) assert.equal(once.ownedItems.includes(id), false, id);
  assert.equal(getPupilById(normalizeState(normalizeState(state)), pupil.id).money, once.money);
});

test("clicking a pupil replaces the previous selection and clicking again clears it", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = toggleSelection(state, pupilId);
  assert.deepEqual(state.selectedPupilIds, [pupilId]);
  const second = getCurrentClass(state).pupils[1].id;
  state = toggleSelection(state, second);
  assert.deepEqual(state.selectedPupilIds, [second]);
  assert.equal(state.selectedPupilId, second);
  state = toggleSelection(state, second);
  assert.deepEqual(state.selectedPupilIds, []);
  assert.equal(state.selectedPupilId, null);
});

test("a whole-class selection survives a reload, minus the pupils that left", () => {
  const raw = createInitialState();
  const ids = getCurrentClass(raw).pupils.map(pupil=>pupil.id);
  raw.selectedPupilIds=[...ids, "removed-pupil", ids[0]];
  raw.selectedPupilId=ids[2];
  // Rewarding the class must pay every hero, not only the focused one.
  assert.deepEqual(normalizeState(raw).selectedPupilIds, ids);
  assert.equal(normalizeState(raw).selectedPupilId, ids[2]);
});

test("select mode clears the single selection, and turning it off clears the bulk selection", () => {
  let state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  state = { ...state, selectedPupilId: pupilId };
  state = setSelectMode(state, true);
  assert.equal(state.selectMode, true);
  assert.equal(state.selectedPupilId, null);

  state = toggleSelection(state, pupilId);
  state = setSelectMode(state, false);
  assert.deepEqual(state.selectedPupilIds, []);
});

test("select all targets only the active class, and clear selection empties it", () => {
  let state = createInitialState();
  state = selectAllInClass(state, "7p");
  const cpIds = getCurrentClass(state).pupils.map((pupil) => pupil.id);
  assert.deepEqual([...state.selectedPupilIds].sort(), [...cpIds].sort());

  state = clearSelection(state);
  assert.deepEqual(state.selectedPupilIds, []);
});

test("toggling the whole class selects every pupil, then clears on the second press", () => {
  let state = createInitialState();
  const ids = getCurrentClass(state).pupils.map((pupil) => pupil.id);
  state = toggleClassSelection(state, "7p");
  assert.deepEqual([...state.selectedPupilIds].sort(), [...ids].sort());
  state = toggleClassSelection(state, "7p");
  assert.deepEqual(state.selectedPupilIds, []);
  assert.equal(toggleClassSelection(state, "missing"), state);
});

test("bulk HP change applies to every selected pupil and clamps at the bounds", () => {
  let state = createInitialState();
  const pupils = getCurrentClass(state).pupils;
  const ids = [pupils[0].id, pupils[1].id];
  state = changeHpMany(state, ids, -99);
  assert.equal(getPupilById(state, ids[0]).hp, 0);
  assert.equal(getPupilById(state, ids[1]).hp, 0);
  assert.equal(isEliminated(getPupilById(state, ids[0])), true);

  state = changeHpMany(state, ids, 2);
  assert.equal(getPupilById(state, ids[0]).hp, 2);
  assert.equal(getPupilById(state, ids[1]).hp, 2);
});

test("normalizeState drops selection ids that no longer exist", () => {
  const state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  const raw = { ...state, selectMode: true, selectedPupilIds: [pupilId, "ghost-id"] };
  const normalized = normalizeState(raw);
  assert.deepEqual(normalized.selectedPupilIds, [pupilId]);
});

test("normalizeState sanitizes imported activity amounts", () => {
  const state = createInitialState();
  const normalized = normalizeState({
    ...state,
    events: [{
      id: "unsafe",
      at: new Date().toISOString(),
      type: "money",
      pupilIds: [],
      amount: "<img src=x onerror=alert(1)>",
      reason: "Imported"
    }]
  });
  assert.equal(normalized.events[0].amount, 0);
  assert.equal(normalized.events[0].reason, "Imported");
});

test("normalizeState migrates legacy CP/VIP classes to 7P/8P", () => {
  const state = createInitialState();
  const legacy = {
    ...state,
    activeClassId: "cp",
    classes: state.classes.map((classroom) =>
      classroom.id === "7p"
        ? { ...classroom, id: "cp", name: "CP" }
        : { ...classroom, id: "vip", name: "VIP" }
    )
  };
  const normalized = normalizeState(legacy);
  assert.deepEqual(normalized.classes.map((classroom) => classroom.name), ["7P", "8P"]);
  assert.equal(normalized.activeClassId, "7p");
});

test("normalizePupil keeps equipped cosmetics even if they are missing from ownedItems", () => {
  const state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  const raw = {
    ...state,
    classes: state.classes.map((classroom) => ({
      ...classroom,
      pupils: classroom.pupils.map((pupil) => {
        if (pupil.id !== pupilId) return pupil;
        return {
          ...pupil,
          hat: "wizard-hat",
          skin: "grammar-mage",
          weapon: "pencil-sword",
          ownedItems: ["starter", "rookie", "no-hat", "no-weapon"]
        };
      })
    }))
  };
  const normalized = normalizeState(raw);
  const pupil = getPupilById(normalized, pupilId);
  assert.equal(pupil.hat, "wizard-hat");
  assert.equal(pupil.skin, "grammar-mage");
  assert.equal(pupil.weapon, "no-weapon");
  assert.equal(isItemOwned(pupil, "wizard-hat"), true);
  assert.equal(isItemOwned(pupil, "grammar-mage"), true);
});

test("a new class is appended, becomes active and starts empty", () => {
  const state = addClass(createInitialState(), "  9P  ");
  assert.equal(state.classes.length, 3);
  const created = state.classes.at(-1);
  assert.equal(created.name, "9P");
  assert.deepEqual(created.pupils, []);
  assert.equal(state.activeClassId, created.id);
  assert.equal(addClass(state, "   "), state);
});

test("normalizePupil migrates the legacy coins field to money", () => {
  const state = createInitialState();
  const pupilId = getCurrentClass(state).pupils[0].id;
  const legacy = {
    ...state,
    classes: state.classes.map((classroom) => ({
      ...classroom,
      pupils: classroom.pupils.map((pupil) => {
        if (pupil.id !== pupilId) return pupil;
        const legacyPupil = { ...pupil, coins: 42 };
        delete legacyPupil.money;
        return legacyPupil;
      })
    }))
  };
  const normalized = normalizeState(legacy);
  assert.equal(getPupilById(normalized, pupilId).money, 42);
  assert.equal(getPupilById(normalized, pupilId).coins, undefined);
});

test("rules are account data with three bilingual lists that survive a round trip", () => {
  const initial = createInitialState();
  assert.deepEqual(Object.keys(getRules(initial)).sort(), ["journey", "money", "xp"]);
  assert.ok(getRules(initial).journey.every((rule) => rule.fr && rule.en));

  let state = addRule(initial, "xp", { fr: "Range ton bureau.", en: "Tidy your desk." });
  assert.equal(getRules(state).xp.at(-1).en, "Tidy your desk.");
  state = setRule(state, "xp", 0, { fr: "Fais tes devoirs !", en: "" });
  assert.deepEqual(getRules(state).xp[0], { fr: "Fais tes devoirs !", en: "Fais tes devoirs !" });
  state = removeRule(state, "xp", 0);
  assert.equal(getRules(state).xp[0].en, "Learn your vocabulary.");

  // A reload keeps an edited empty list instead of restoring the defaults.
  state = removeRule(removeRule(state, "money", 1), "money", 1);
  state = removeRule(state, "money", 0);
  assert.deepEqual(normalizeState(state).rules.money, []);

  // Old accounts with no rules keep the current copy in both languages.
  const legacy = { ...createInitialState(), classes: createInitialState().classes };
  delete legacy.rules;
  const restored = getRules(normalizeState(legacy));
  assert.ok(restored.journey.length === 7 && restored.journey[0].fr.length > 0);
  assert.ok(restored.money[0].en.length > 0);
});

test("names are bounded where they are typed, so a long name cannot block saving", () => {
  let state = createInitialState({ samples: false });
  state = createClass(state, { name: "x".repeat(140) });
  const classroom = getCurrentClass(state);
  assert.equal(classroom.name.length, 80);
  state = addPupil(state, classroom.id, { name: "y".repeat(140) });
  const pupil = getCurrentClass(state).pupils[0];
  assert.equal(pupil.name.length, 80);
  assert.ok(isStateDocument(state), "a bounded name keeps the state saveable");
  state = renamePupil(state, pupil.id, "z".repeat(140));
  assert.equal(getPupilById(state, pupil.id).name.length, 80);
  // A control character would make the whole state unsaveable too.
  state = addPupil(state, classroom.id, { name: "Ada\u0000Lovelace" });
  assert.ok(isStateDocument(state));
  assert.equal(getCurrentClass(state).pupils.at(-1).name, "Ada Lovelace");
});

test("a legacy CP class next to a 7P keeps unique ids and stays saveable", () => {
  const legacy = {
    revision: 0,
    activeClassId: "CP",
    selectedPupilId: null,
    selectMode: false,
    selectedPupilIds: [],
    classes: [
      { id: "CP", name: "CP", pupils: [] },
      { id: "7P", name: "7P", pupils: [] }
    ],
    events: []
  };
  const state = normalizeState(legacy);
  const ids = state.classes.map((classroom) => classroom.id);
  assert.equal(new Set(ids).size, ids.length, `duplicate class ids: ${ids.join(", ")}`);
  // CP and 7P both migrate to 7P: the second keeps a suffix instead of colliding.
  assert.equal(ids[0], "7P");
  assert.match(ids[1], /^7P-[0-9a-f]{6}$/);
  assert.ok(isStateDocument(state), "a migrated state must remain saveable");
});

test("the schema bounds are enforced where classes and pupils are created", () => {
  let state = createInitialState({ samples: false });
  for (let index = 0; index < 50; index += 1) state = createClass(state, { name: `Class ${index}` });
  assert.equal(state.classes.length, 50);
  assert.equal(createClass(state, { name: "One too many" }), state);
  assert.ok(isStateDocument(state));

  const classroom = getCurrentClass(state);
  for (let index = 0; index < 300; index += 1) state = addPupil(state, classroom.id, { name: `Pupil ${index}` });
  assert.equal(state.classes.find((item) => item.id === classroom.id).pupils.length, 300);
  assert.equal(addPupil(state, classroom.id, { name: "One too many" }), state);
  assert.ok(isStateDocument(state));
});

test("addClass cleans control characters like every other name entry point", () => {
  let state = createInitialState({ samples: false });
  state = addClass(state, "7P\nGroupe B");
  assert.equal(state.classes.at(-1).name, "7P Groupe B");
  assert.ok(isStateDocument(state));
  state = addClass(state, "x".repeat(120));
  assert.equal(state.classes.at(-1).name.length, 60);
});

test("a sparse pupils array is rejected instead of becoming nulls", () => {
  const sparse = { classes: [{ id: "a", name: "A", pupils: new Array(3) }] };
  assert.equal(isStateDocument(sparse), false);
});
