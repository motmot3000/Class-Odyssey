/* Game catalogue and immutable classroom transitions, shared by UI and tests.
 * Normalization is also a compatibility boundary: preserve earned counters
 * and migrate historical item IDs rather than silently resetting progress.
 */
import { isStateDocument, isRecord, isIdentifier, cleanName, MAX_CLASSES, MAX_PUPILS_PER_CLASS } from "./state-schema.mjs";
import { defaultRules } from "./i18n.mjs";

// Historical persisted prefix; changing it would orphan unsynced local state.
export const STORAGE_KEY = "classquest:v1";
// Imported counters must remain renderable and exactly representable as numbers.
const MAX_HEARTS = 100;
const MAX_COUNTER = Number.MAX_SAFE_INTEGER;
export const RULE_SECTIONS = ["journey", "xp", "money"];
const MAX_RULE_LENGTH = 240;
const MAX_RULES_PER_SECTION = 30;
// A custom order is fulfilled by hand: twenty per pupil outlasts a school year,
// and a full class at the cap stays far below the server's 4 MB state limit.
const MAX_CUSTOM_ORDERS = 20;
// Same bound as the order form's textarea.
const MAX_ORDER_NOTE_LENGTH = 500;

export const SKINS = [
  {
    id: "starter",
    name: "Scout",
    minLevel: 1,
    colors: ["#64d2ff", "#f7d65a", "#24233a"],
    reward: "Scout outfit",
    description: "Scout outfit with a scarf.",
    price: 0
  },
  {
    id: "bard",
    name: "Bard",
    minLevel: 1,
    colors: ["#a4566b", "#e7cf9a", "#2a1a22"],
    reward: "Bard outfit",
    description: "A rose tunic with a cream sash and a music pin.",
    price: 10
  },
  {
    id: "vocab-ranger",
    name: "Ranger",
    minLevel: 2,
    colors: ["#1fbf92", "#f4c64e", "#1b2f3f"],
    reward: "Ranger outfit",
    description: "Green tunic with a brown adventurer's capelet and hood.",
    price: 20
  },
  {
    id: "grammar-mage",
    name: "Mage",
    minLevel: 3,
    colors: ["#8f6cff", "#ff7b92", "#241a3a"],
    reward: "Mage outfit",
    description: "Long purple mage robe with a cape.",
    price: 35,
    coversLegs: true
  },
  {
    id: "scholar",
    name: "Scholar",
    minLevel: 3,
    colors: ["#6b2737", "#d4a843", "#2c303a"],
    reward: "Scholar outfit",
    description: "Burgundy academic robe with a gold-edged stole worn round the neck, a book satchel and a parchment scroll.",
    price: 45,
    coversLegs: true
  },
  {
    id: "story-keeper",
    name: "Warrior",
    minLevel: 5,
    colors: ["#ffb545", "#3f8cff", "#2d2638"],
    reward: "Warrior outfit",
    description: "Red armor with a cape and leg guards.",
    price: 50,
    coversLegs: true
  },
  {
    id: "pirate",
    name: "Pirate",
    minLevel: 5,
    colors: ["#1c2738", "#a8242c", "#eae3d2"],
    reward: "Pirate outfit",
    description: "Laced cream poet shirt, gold-braided navy captain's waistcoat and a knotted crimson sash.",
    price: 60,
    coversLegs: true
  },
  {
    id: "druid",
    name: "Druid",
    minLevel: 6,
    colors: ["#2c5738", "#4ce28a", "#5a3c26"],
    reward: "Druid outfit",
    description: "Moss robe under a two-layer mantle of leaves and a hood, an embroidered vine, an emerald amulet and a golden sickle.",
    price: 50,
    coversLegs: true
  },
  {
    id: "cartographer",
    name: "Map Maker",
    minLevel: 6,
    colors: ["#2d6468", "#b49962", "#1d4144"],
    reward: "Map Maker outfit",
    description: "Explorer coat with a map satchel, a compass and a spyglass.",
    price: 50,
    coversLegs: true
  },
  {
    id: "black-mage",
    name: "Black Mage",
    minLevel: 7,
    colors: ["#8e2a2f", "#e2bc70", "#1d191d"],
    reward: "Black Mage outfit",
    description: "Crimson robe with a pointed black mantle and glowing runes.",
    price: 60,
    coversLegs: true
  },
  {
    id: "alchemist",
    name: "Alchemist",
    minLevel: 7,
    colors: ["#7a4b27", "#62f08c", "#27221f"],
    reward: "Alchemist outfit",
    description: "Leather apron, glowing potions and a mantle with magic signs.",
    price: 60,
    coversLegs: true
  },
  {
    id: "honor-knight",
    name: "Knight",
    minLevel: 7,
    colors: ["#33507e", "#e2bc70", "#152036"],
    reward: "Knight armor",
    description: "Blue knight armor with gold trim and full leg plates.",
    price: 70,
    coversLegs: true
  },
  {
    id: "healer",
    name: "Healer",
    minLevel: 8,
    colors: ["#e2dbca", "#2c7470", "#b49962"],
    reward: "Healer outfit",
    description: "White robe with a teal tabard, a hood and healing potions.",
    price: 70,
    coversLegs: true
  },
  {
    id: "viking",
    name: "Viking",
    minLevel: 8,
    colors: ["#2e3c50", "#6e5d4e", "#a8773b"],
    reward: "Viking outfit",
    description: "Nordic tunic with a wolf-fur shoulder pelt, studded leather baldric and bronze medallion.",
    price: 70,
    coversLegs: true
  },
  {
    id: "soccer-kit",
    name: "Soccer Kit",
    minLevel: 9,
    colors: ["#1d52b3", "#eff2f6", "#122d64"],
    reward: "Soccer kit",
    description: "Royal blue #10 jersey, white athletic shorts and striped football socks.",
    price: 100,
    coversLegs: true
  },
  {
    id: "tuxedo",
    name: "Tuxedo",
    minLevel: 10,
    colors: ["#121419", "#f4f4f0", "#d9b25c"],
    reward: "Tuxedo",
    description: "Black dinner jacket with a satin shawl collar, pleated white shirt, black satin bow tie and satin-striped trousers.",
    price: 100,
    coversLegs: true
  },
  {
    id: "horse-keeper",
    name: "Horse Keeper",
    minLevel: 10,
    colors: ["#c2cbd1", "#6b2336", "#e8e0cb"],
    reward: "Horse Keeper armor",
    description: "Shining silver armor with gold horseshoes and a white cape.",
    price: 100,
    coversLegs: true
  },
  {
    id: "grand-archmage",
    name: "Grand Archmage",
    minLevel: 11,
    colors: ["#4b286e", "#58e8e0", "#d6a83e"],
    reward: "Grand Archmage robe",
    description: "Amethyst robe with rune stoles, a starlit mantle with gold-tipped points, a flared high collar and a gold arcane circle.",
    price: 100,
    coversLegs: true
  },
  {
    id: "samurai",
    name: "Samurai",
    minLevel: 12,
    colors: ["#941d24", "#1a1d24", "#d9ae48"],
    reward: "Samurai armor",
    description: "Black lacquered armor laced with scarlet silk, broad sode shoulder guards, a gold crest and an indigo hakama.",
    price: 100,
    coversLegs: true
  },
  {
    // The ID predates the name; saved inventories still refer to it.
    id: "realm-sovereign",
    name: "King of Class Odyssey",
    minLevel: 15,
    colors: ["#8a1e26", "#d6a83e", "#f4f0e6"],
    reward: "King of Class Odyssey regalia",
    description: "Gilded royal plate armor with a ruby sunburst crest and a floor-length ermine-trimmed scarlet cape.",
    price: 150,
    coversLegs: true
  }
];

export const TITLES = [
  { id: "rookie", name: "Rookie", minLevel: 1, price: 0, description: "The first step of the quest." },
  { id: "perfect-pupil", name: "Pupil", minLevel: 2, price: 20, description: "A good student badge." },
  { id: "pathfinder", name: "Explorer", minLevel: 3, price: 30, description: "For curious students." },
  { id: "scholar-virtuoso", name: "Star", minLevel: 4, price: 45, description: "A shining star in class." },
  { id: "realm-champion", name: "Champion", minLevel: 5, price: 55, description: "A true class champion." },
  { id: "grand-archon", name: "Leader", minLevel: 6, price: 65, description: "A great team leader." },
  { id: "paragon-sovereign", name: "King", minLevel: 10, price: 80, description: "The supreme royal title." },
  { id: "grammar-master", name: "Master", minLevel: 12, price: 100, description: "English language master." },
  { id: "class-legend", name: "Legend", minLevel: 15, price: 150, description: "The ultimate classroom legend." }
];

export const HATS = [
  { id: "no-hat", name: "No Hat", minLevel: 1, price: 0, description: "No hat on your head." },
  { id: "feather-beret", name: "Beret", minLevel: 2, price: 20, description: "A smart green beret with a gold pin." },
  { id: "wizard-hat", name: "Wizard Hat", minLevel: 3, price: 30, description: "A tall pointed wizard hat." },
  { id: "santa-hat", name: "Santa Hat", minLevel: 5, price: 30, description: "A cosy red Santa hat with white fur, a pompom and holly." },
  { id: "classy-hat", name: "Classy Hat", minLevel: 5, price: 55, description: "A refined black top hat." },
  { id: "steel-helm", name: "Helmet", minLevel: 7, price: 75, description: "Horned steel knight helmet." },
  { id: "gold-crown", name: "King's Crown", minLevel: 10, price: 100, description: "A jewelled gold crown for the greatest heroes." },
  { id: "straw-hat", name: "Straw Hat", minLevel: 12, price: 85, description: "The pirate captain's straw hat: a rounded crown, a wide brim and a bold red band." }
];

/* Older saves wore eyewear in the hat slot and could own the withdrawn Royal
 * Crown. Eyewear moves to the accessory slot; the Royal Crown becomes the
 * King's Crown, which now holds its level-10 place. */
const MOVED_TO_ACCESSORIES = new Set(["explorer-cap", "sunglasses"]);
const RENAMED_ITEMS = { "celestial-crown": "gold-crown" };
/* Withdrawn items, with the price a pupil paid. They leave the inventory and
 * the coins come back in the same step, so the refund happens only once. */
const RETIRED_ITEMS = { suit: 75, "evening-gown": 115, "royal-heir": 135, "pierced-ears": 50, "classy-dress": 55, pigtails: 65, "long-braid": 75, "royal-hair": 90 };

/* Blades, wands and staves are held in the right fist, shields on the left
 * arm: both can be worn together. Ordered by level; Epic Sword is the rarest. */
export const WEAPONS = [
  { id: "no-weapon", name: "Empty Hands", minLevel: 1, price: 0, description: "Ready for adventure." },
  { id: "templar-dagger", name: "Templar Dagger", minLevel: 3, price: 30, description: "A broad dagger with a red cross pommel." },
  { id: "battle-axe", name: "Battle Axe", minLevel: 4, price: 40, description: "A bearded steel axe on an oak handle." },
  { id: "medieval-sword", name: "Knight's Sword", minLevel: 4, price: 45, description: "A long steel sword with a corded grip." },
  { id: "lore-lantern", name: "Lantern", minLevel: 5, price: 50, description: "A brass-and-iron adventurer's lantern glowing with warm golden light." },
  { id: "spell-grimoire", name: "Magic Book", minLevel: 5, price: 50, description: "A spellbook with a glowing gem, carried by its strap." },
  { id: "metal-wand", name: "Silver Wand", minLevel: 5, price: 55, description: "A short silver wand with an emerald between two flame horns." },
  { id: "hunting-bow", name: "Bow", minLevel: 6, price: 65, description: "A curved wooden bow, with a quiver of arrows on your back." },
  { id: "japanese-blade", name: "Katana", minLevel: 7, price: 75, description: "A curved katana with a round tsuba and a silk-wrapped hilt." },
  { id: "war-hammer", name: "War Hammer", minLevel: 7, price: 80, description: "A heavy steel hammer with a bronze band." },
  { id: "wooden-staff", name: "Mage Staff", minLevel: 8, price: 90, description: "A tall oak staff cradling a glowing stone." },
  { id: "knight-spear", name: "Spear", minLevel: 8, price: 95, description: "A knight's spear with a steel blade and gold bands." },
  { id: "royal-scepter", name: "Royal Scepter", minLevel: 10, price: 110, description: "A golden scepter with a blue orb, to match the King's Crown." },
  { id: "epic-sword", name: "Epic Sword", minLevel: 10, price: 120, description: "A legendary blade with a crescent guard and glowing crystals." }
];

export const SHIELDS = [
  { id: "no-shield", name: "No Shield", minLevel: 1, price: 0, description: "A free left hand." },
  { id: "wooden-shield", name: "Wooden Shield", minLevel: 2, price: 20, description: "A round plank shield with an iron boss." },
  { id: "stop-shield", name: "Stop Shield", minLevel: 3, price: 30, description: "An octagonal STOP sign reinforced with iron straps." },
  { id: "knight-shield", name: "Knight's Shield", minLevel: 4, price: 50, description: "A domed bronze shield with a braided gold rim." },
  { id: "police-shield", name: "Police Shield", minLevel: 5, price: 50, description: "A compact navy tactical shield with a viewing slot and gold badge." },
  { id: "dragon-shield", name: "Dragon Shield", minLevel: 7, price: 50, description: "A blued-steel heater shield embossed with twin golden dragons." },
  { id: "roman-shield", name: "Roman Shield", minLevel: 8, price: 50, description: "A curved crimson legionary shield adorned with golden wings." },
  { id: "viking-shield", name: "Viking Shield", minLevel: 9, price: 70, description: "A dark oak round shield carved with twin golden dragons and copper trim." },
  { id: "hero-shield", name: "Hero Shield", minLevel: 10, price: 100, description: "A blue heater shield bearing a red phoenix." },
  { id: "american-shield", name: "American Shield", minLevel: 12, price: 100, description: "A red, silver and blue star shield forged from satin alloy." },
  { id: "crystal-shield", name: "Crystal Shield", minLevel: 13, price: 150, description: "A curved gilded shield inlaid with luminous emerald crystal." }
];

/* Interchangeable footwear: Classic Shoes are the detached default boots every
 * hero starts with; the 8 paid pairs progress from level 3 to level 12. */
export const SHOES = [
  { id: "classic-shoes", name: "Classic Shoes", minLevel: 1, price: 0, description: "Sturdy brown adventurer boots." },
  { id: "leather-boots", name: "Tall Boots", minLevel: 3, price: 30, description: "Chestnut mid-calf leather boots with a folded suede cuff." },
  { id: "flip-flops", name: "Flip-Flops", minLevel: 5, price: 30, description: "Bright turquoise and coral summer flip-flops." },
  { id: "adventurer-boots", name: "Adventurer Boots", minLevel: 5, price: 50, description: "Rugged laced hiking boots with brass eyelets and a cleated sole." },
  { id: "gladiator-sandals", name: "Gladiator Sandals", minLevel: 6, price: 60, description: "Heroic strapped leather sandals rising up the shin." },
  { id: "sneakers", name: "Sneakers", minLevel: 7, price: 50, description: "Crisp white and blue sporty sneakers." },
  { id: "rain-boots", name: "Rain Boots", minLevel: 8, price: 60, description: "Glossy yellow rain boots with a navy tread sole." },
  { id: "dress-shoes", name: "Dress Shoes", minLevel: 8, price: 80, description: "Sleek glossy black patent Oxford shoes." },
  { id: "cowboy-boots", name: "Cowboy Boots", minLevel: 10, price: 100, description: "Pointed cognac western boots with steel tips, gold stitching and spurs." }
];

/* Short and Long are the delivered cuts, free and shared by both characters:
 * a boy starts on Short, a girl on Long. The old sculpted Afro is withdrawn;
 * the previous delivered Short became the Spiky unlock. */
export const HAIRS = [
  { id: "short", name: "Short Hair", minLevel: 1, price: 0, description: "A classic short cut with a swept side fringe." },
  { id: "long", name: "Long Hair", minLevel: 1, price: 0, description: "Nice long hair." },
  { id: "medium-cut", name: "Medium Cut", minLevel: 3, price: 30, description: "A wavy medium-length cut with a side-swept fringe." },
  { id: "bald", name: "Bald", minLevel: 2, price: 20, description: "A clean fully shaved head." },
  { id: "curly", name: "Braid", minLevel: 3, price: 30, description: "A neat long braid with bangs." },
  { id: "spiky", name: "Spiky Hair", minLevel: 6, price: 50, description: "Bold short hair with visible spikes." },
  { id: "bun", name: "Bun", minLevel: 6, price: 50, description: "A twisted bun held by a gold pin, with a swept fringe." },
  { id: "ponytail", name: "Ponytail", minLevel: 6, price: 55, description: "A sleek high ponytail cascading in wavy locks with a gold band." }
];

export const HAIR_COLORS = [
  { id: "brown-hair", name: "Brown", minLevel: 1, price: 0, description: "Classic brown hair." },
  { id: "blond-hair", name: "Blond", minLevel: 3, price: 30, description: "Warm golden-blond hair." },
  { id: "black-hair", name: "Black", minLevel: 3, price: 30, description: "Deep black hair." },
  { id: "white-hair", name: "White", minLevel: 3, price: 30, description: "Bright silver-white hair." },
  { id: "red-hair", name: "Red", minLevel: 5, price: 50, description: "Bold red hair." },
  { id: "green-hair", name: "Green", minLevel: 5, price: 50, description: "Enchanted green hair." },
  { id: "blue-hair", name: "Blue", minLevel: 5, price: 50, description: "Vivid blue hair." }
];

/* Eye colours tint the delivered iris at runtime, so no extra mesh ships for
 * them. Brown is the default every hero starts with. */
export const EYE_COLORS = [
  { id: "brown-eyes", name: "Brown", minLevel: 1, price: 0, color: "#6E4A2E", description: "Classic brown eyes." },
  { id: "green-eyes", name: "Green", minLevel: 3, price: 30, color: "#2F4C36", description: "Fresh green eyes." },
  { id: "blue-eyes", name: "Blue", minLevel: 4, price: 30, color: "#3B5E86", description: "Bright blue eyes." },
  { id: "red-eyes", name: "Red", minLevel: 6, price: 50, color: "#7E3A34", description: "Striking red eyes." },
  { id: "violet-eyes", name: "Violet", minLevel: 8, price: 50, color: "#63497F", description: "Mysterious violet eyes." }
];

/* One accessory at a time. Eyewear sits on the face; Elf Ears replace the
 * rounded human ears every hero has with the delivered pointed ones. */
export const ACCESSORIES = [
  { id: "no-accessory", name: "No Accessory", minLevel: 1, price: 0, description: "Natural human ears." },
  { id: "explorer-cap", name: "Goggles", minLevel: 1, price: 15, description: "Brass explorer goggles worn on the forehead." },
  { id: "sunglasses", name: "Sunglasses", minLevel: 2, price: 25, description: "Stylish black sunglasses." },
  { id: "elf-ears", name: "Elf Ears", minLevel: 4, price: 30, description: "Long pointed elf ears." },
  { id: "pirate-eyepatch", name: "Pirate Eyepatch", minLevel: 5, price: 35, description: "A stitched black leather captain's eyepatch with a diagonal strap." }
];

export const PETS = [
  { id: "no-pet", name: "No Pet", minLevel: 1, price: 0, description: "Adventure without a companion." },
  { id: "meadow-rabbit", name: "Meadow Rabbit", minLevel: 1, price: 10, description: "A tiny, quiet cream rabbit with hazel eyes." },
  { id: "fripouille", name: "Fripouille", minLevel: 3, price: 40, description: "A curious ginger-and-white tabby cat." },
  { id: "pocket-turtle", name: "Pocket Turtle", minLevel: 4, price: 50, description: "A friendly little tortoise out for a walk, with a warm tan-and-umber shell and scaly legs." },
  { id: "ranger-dog", name: "Ranger Dog", minLevel: 5, price: 50, description: "A loyal golden Labrador dog." },
  { id: "snow-owl", name: "Snowy Owl", minLevel: 6, price: 70, description: "A bright snowy owl with luminous golden eyes perched on your shoulder." },
  { id: "scarlet-parrot", name: "Scarlet Parrot", minLevel: 7, price: 50, description: "A bright scarlet macaw that rides on your shoulder." },
  { id: "forest-fox", name: "Forest Fox", minLevel: 8, price: 90, description: "A friendly russet woodland fox with warm hazel eyes and a fluffy white-tipped tail." },
  { id: "starry-dragon", name: "Starry Dragon", minLevel: 10, price: 100, description: "A proud turquoise, coral and gold dragon with bright golden eyes." },
  { id: "royal-pony", name: "Royal Horse", minLevel: 15, price: 150, description: "An armored royal steed with a gilded forehead plate, steel neck barding, a crimson-and-gold caparison and a mahogany saddle." }
];

export const SKIN_TONES = [
  { id: "light", name: "Light Skin", color: "#f0c9a4", minLevel: 1, price: 0, description: "A natural light skin tone." },
  { id: "medium", name: "Medium Skin", color: "#dfae7e", minLevel: 1, price: 0, description: "A natural medium skin tone." },
  { id: "tan", name: "Tan Skin", color: "#c68a55", minLevel: 1, price: 0, description: "A natural tan skin tone." },
  { id: "brown", name: "Brown Skin", color: "#9a6440", minLevel: 1, price: 0, description: "A natural brown skin tone." },
  { id: "dark", name: "Dark Skin", color: "#6b452f", minLevel: 1, price: 0, description: "A natural dark skin tone." }
];

export const SHOP_ITEMS = [
  ...SKINS.map((item) => ({ ...item, type: "outfit" })),
  ...HATS.map((item) => ({ ...item, type: "hat" })),
  ...WEAPONS.map((item) => ({ ...item, type: "weapon" })),
  ...SHIELDS.map((item) => ({ ...item, type: "shield" })),
  ...SHOES.map((item) => ({ ...item, type: "shoes" })),
  ...HAIRS.map((item) => ({ ...item, type: "hair" })),
  ...HAIR_COLORS.map((item) => ({ ...item, type: "hairColor" })),
  ...EYE_COLORS.map((item) => ({ ...item, type: "eyeColor" })),
  ...ACCESSORIES.map((item) => ({ ...item, type: "accessory" })),
  ...PETS.map((item) => ({ ...item, type: "pet" })),
  ...TITLES.map((item) => ({ ...item, type: "title" })),
  ...SKIN_TONES.map((item) => ({ ...item, type: "tone" }))
];

const CLASS_NAMES = ["7P", "8P"];

// Maps the original class ids/names ("CP"/"VIP") to the renamed ones ("7P"/"8P").
const LEGACY_CLASS_MAP = { cp: "7p", vip: "8p", CP: "7P", VIP: "8P" };

/* Demo fixtures are opt-in at the call site; new accounts and damaged caches
   must never acquire fictional pupils as if they were saved classroom data. */
export function createInitialState({ samples = true } = {}) {
  const pupilsOf = (classId, names) => (samples ? samplePupils(classId, names) : []);

  return {
    revision: 0,
    activeClassId: samples ? "7p" : null,
    selectedPupilId: null,
    selectMode: false,
    selectedPupilIds: [],
    classes: samples ? [
      { id: "7p", name: "7P", pupils: pupilsOf("7p", [["Alex", "boy"], ["Mia", "girl"], ["Noah", "boy"], ["Lina", "girl"]]) },
      { id: "8p", name: "8P", pupils: pupilsOf("8p", [["Emma", "girl"], ["Leo", "boy"], ["Sara", "girl"], ["Niko", "boy"]]) }
    ] : [],
    rules: defaultRules(),
    events: []
  };
}

/* Only a document that is not a state at all becomes an empty classroom. A
 * damaged class or pupil is repaired or dropped on its own: rejecting the
 * whole document used to load an empty classroom over the saved one. */
export function normalizeState(rawState) {
  if (!isRecord(rawState) || !Array.isArray(rawState.classes)) {
    return createInitialState({ samples: false });
  }

  const classIds = new Set();
  const pupilIds = new Set();
  const state = {
    ...rawState,
    revision: Number.isSafeInteger(rawState.revision) && rawState.revision >= 0 ? rawState.revision : 0,
    activeClassId: migrateClassValue(rawState.activeClassId) || rawState.classes[0]?.id || null,
    selectedPupilId: rawState.selectedPupilId || null,
    selectMode: Boolean(rawState.selectMode),
    selectedPupilIds: Array.isArray(rawState.selectedPupilIds) ? [...new Set(rawState.selectedPupilIds)] : [],
    classes: Array.from(rawState.classes).filter(isRecord).slice(0, MAX_CLASSES).map((classroom, index) => {
      const fallbackId = CLASS_NAMES[index]?.toLowerCase() || cryptoId();
      const fallbackName = CLASS_NAMES[index] || "Class";
      return {
        id: claimId(migrateClassValue(classroom.id), classIds, fallbackId),
        name: cleanName(migrateClassValue(classroom.name)) || fallbackName,
        pupils: Array.isArray(classroom.pupils)
          ? Array.from(classroom.pupils).filter(isRecord).slice(0, MAX_PUPILS_PER_CLASS)
            .map((pupil) => normalizePupil({ ...pupil, id: claimId(pupil.id, pupilIds) }))
          : []
      };
    }),
    events: Array.isArray(rawState.events)
      ? rawState.events
        .filter((event) => event && typeof event === "object")
        .map(normalizeEvent)
        .slice(0, 80)
      : []
  };

  state.rules = normalizeRules(rawState.rules);

  if (!getClassById(state, state.activeClassId)) {
    state.activeClassId = state.classes[0]?.id || null;
  }

  if (state.selectedPupilId && !getPupilById(state, state.selectedPupilId)) {
    state.selectedPupilId = null;
  }

  // A whole-class selection is real state: the console rewards every selected
  // pupil, so keeping only one id silently paid a single hero.
  state.selectedPupilIds = [...new Set(state.selectedPupilIds.filter((id) => getPupilById(state, id)))];

  return state;
}

/* True when normalizeState must drop or rewrite invalid entries rather than
 * only migrate the document, so a caller can keep the original first. */
export function stateNeedsRepair(rawState) {
  return !isStateDocument(rawState, { strict: true });
}

function migrateClassValue(value) {
  return Object.hasOwn(LEGACY_CLASS_MAP, value) ? LEGACY_CLASS_MAP[value] : value;
}

/* A missing, blank, oversized or repeated id gets a fresh one instead of
 * invalidating the document. A legacy CP and a 7P both migrate to 7p, so the
 * later one keeps a suffix. */
function claimId(id, taken, fallback = cryptoId()) {
  let key = isIdentifier(id) ? String(id) : fallback;
  if (taken.has(key)) key = `${key}-${cryptoId().slice(0, 6)}`;
  if (taken.has(key) || !isIdentifier(key)) key = cryptoId();
  taken.add(key);
  return key;
}

/* ---------- Classroom rules ----------
 * Rules are account data so each teacher adapts them and the server keeps one
 * copy per account. Each entry is a {fr, en} pair; an empty list is preserved,
 * while a missing list falls back to the current defaults.
 */

export function normalizeRules(rawRules) {
  const defaults = defaultRules();
  const source = isRecord(rawRules) ? rawRules : {};
  const rules = {};
  for (const section of RULE_SECTIONS) {
    rules[section] = Array.isArray(source[section])
      ? source[section].map(normalizeRule).filter(Boolean).slice(0, MAX_RULES_PER_SECTION)
      : defaults[section];
  }
  return rules;
}

export function getRules(state) {
  const rules = state?.rules;
  return rules && RULE_SECTIONS.every((section) => Array.isArray(rules[section]))
    ? rules
    : defaultRules();
}

export function addRule(state, section, text) {
  const rule = normalizeRule(text);
  if (!rule) return state;
  return updateRules(state, section, (list) => [...list, rule].slice(0, MAX_RULES_PER_SECTION));
}

export function setRule(state, section, index, text) {
  const rule = normalizeRule(text);
  if (!rule) return state;
  return updateRules(state, section, (list) => list.map((item, position) => (position === index ? rule : item)));
}

export function removeRule(state, section, index) {
  return updateRules(state, section, (list) => list.filter((_, position) => position !== index));
}

function updateRules(state, section, updater) {
  if (!RULE_SECTIONS.includes(section)) return state;
  const rules = getRules(state);
  const list = rules[section] || [];
  const next = updater(list);
  if (next === list) return state;
  return { ...state, rules: { ...rules, [section]: next } };
}

function normalizeRule(rule) {
  if (typeof rule === "string") {
    const text = rule.trim().slice(0, MAX_RULE_LENGTH);
    return text ? { fr: text, en: text } : null;
  }
  if (!isRecord(rule)) return null;
  const fr = String(rule.fr ?? rule.en ?? "").trim().slice(0, MAX_RULE_LENGTH);
  const en = String(rule.en ?? "").trim().slice(0, MAX_RULE_LENGTH);
  if (!fr && !en) return null;
  return { fr: fr || en, en: en || fr };
}

/* A new class starts empty and becomes the active one so its hero roster is
 * the obvious next workspace. Names are trimmed and capped for safety. */
export function addClass(state, name) {
  const trimmed = cleanName(name, 60);
  if (!trimmed) return state;
  if (state.classes.length >= MAX_CLASSES) return state;
  const id = cryptoId();
  return {
    ...state,
    activeClassId: id,
    selectedPupilId: null,
    selectedPupilIds: [],
    classes: [...state.classes, { id, name: trimmed, pupils: [] }]
  };
}

export function addPupil(state, classId, { name, gender, skinTone } = {}) {
  const trimmedName = cleanName(name);
  if (!trimmedName) return state;
  const target = getClassById(state, classId);
  if (!target || target.pupils.length >= MAX_PUPILS_PER_CLASS) return state;

  return updateClass(state, classId, (classroom) => ({
    ...classroom,
    pupils: [
      ...classroom.pupils,
      normalizePupil({
        id: cryptoId(),
        name: trimmedName,
        hp: 5,
        maxHp: 5,
        xp: 0,
        level: 1,
        skin: "starter",
        title: "rookie",
        gender,
        skinTone
      })
    ]
  }));
}

/* Selecting a class focuses its board and clears any cross-class selection. */
export function setActiveClass(state, classId) {
  if (!getClassById(state, classId)) return state;
  return {
    ...state,
    activeClassId: classId,
    selectedPupilId: null,
    selectMode: false,
    selectedPupilIds: []
  };
}

/* A brand-new classroom starts empty unless the teacher lists student names.
 * The new class becomes active so its roster is immediately ready to fill. */
export function createClass(state, { name, students = [] } = {}) {
  const trimmedName = cleanName(name);
  if (!trimmedName) return state;
  // Producing a document the schema rejects blocks every save: stop at the cap.
  if (state.classes.length >= MAX_CLASSES) return state;

  const classroom = { id: cryptoId(), name: trimmedName, pupils: [] };
  const next = setActiveClass({ ...state, classes: [...state.classes, classroom] }, classroom.id);
  return students.reduce((acc, studentName) => addPupil(acc, classroom.id, { name: studentName }), next);
}

export function removePupil(state, pupilId) {
  return {
    ...state,
    selectedPupilId: state.selectedPupilId === pupilId ? null : state.selectedPupilId,
    selectedPupilIds: state.selectedPupilIds.filter((id) => id !== pupilId),
    classes: state.classes.map((classroom) => ({
      ...classroom,
      pupils: classroom.pupils.filter((pupil) => pupil.id !== pupilId)
    }))
  };
}

export function renamePupil(state, pupilId, name) {
  const trimmedName = cleanName(name);
  if (!trimmedName) return state;

  return mapPupil(state, pupilId, (pupil) => ({
    ...pupil,
    name: trimmedName
  }));
}

export function restoreHpAll(state, classId) {
  return updateClass(state, classId, (classroom) => ({
    ...classroom,
    pupils: classroom.pupils.map((pupil) => ({ ...pupil, hp: pupil.maxHp }))
  }));
}

export function importState(jsonText) {
  let raw;
  try {
    raw = JSON.parse(jsonText);
  } catch {
    throw new Error("The file is not valid JSON.");
  }

  if (!isStateDocument(raw)) {
    throw new Error("This file is not a Class Odyssey backup.");
  }

  return normalizeState(raw);
}

export function awardXp(state, pupilIds, amount, reason = "XP") {
  const xpAmount = nonNegativeInteger(amount, 0);
  if (xpAmount <= 0 || pupilIds.length === 0) return state;

  const idSet = existingPupilIds(state, pupilIds);
  if (!idSet.size) return state;
  const nextState = {
    ...state,
    classes: state.classes.map((classroom) => ({
      ...classroom,
      pupils: classroom.pupils.map((pupil) =>
        idSet.has(pupil.id) ? applyXp(pupil, xpAmount) : pupil
      )
    }))
  };

  return appendEvent(nextState, {
    type: "xp",
    pupilIds: [...idSet],
    amount: xpAmount,
    reason
  });
}

export function changeHp(state, pupilId, delta) {
  // Hearts are whole, like XP and coins: the fractional part is dropped.
  const hpDelta = Math.trunc(Number(delta));
  if (!Number.isFinite(hpDelta) || hpDelta === 0 || !getPupilById(state, pupilId)) return state;

  const nextState = mapPupil(state, pupilId, (pupil) => ({
    ...pupil,
    hp: clamp(pupil.hp + hpDelta, 0, pupil.maxHp)
  }));

  return appendEvent(nextState, {
    type: "hp",
    pupilIds: [pupilId],
    amount: hpDelta,
    reason: hpDelta > 0 ? "HP restored" : "HP lost"
  });
}

export function changeHpMany(state, pupilIds, delta) {
  const hpDelta = Math.trunc(Number(delta));
  if (!Number.isFinite(hpDelta) || hpDelta === 0 || pupilIds.length === 0) return state;

  const idSet = existingPupilIds(state, pupilIds);
  if (!idSet.size) return state;
  const nextState = {
    ...state,
    classes: state.classes.map((classroom) => ({
      ...classroom,
      pupils: classroom.pupils.map((pupil) =>
        idSet.has(pupil.id) ? { ...pupil, hp: clamp(pupil.hp + hpDelta, 0, pupil.maxHp) } : pupil
      )
    }))
  };

  return appendEvent(nextState, {
    type: "hp",
    pupilIds: [...idSet],
    amount: hpDelta,
    reason: hpDelta > 0 ? "HP restored" : "HP lost"
  });
}

export function setSelectMode(state, enabled) {
  return {
    ...state,
    selectMode: Boolean(enabled),
    selectedPupilIds: enabled ? state.selectedPupilIds : [],
    selectedPupilId: enabled ? null : state.selectedPupilId
  };
}

export function toggleSelection(state, pupilId) {
  if (!getPupilById(state, pupilId)) return state;
  // Tapping the only selected pupil clears the selection; tapping one pupil of a
  // group narrows the group to it instead of wiping the selection.
  const sole = state.selectedPupilIds.length === 1 && state.selectedPupilIds[0] === pupilId;
  return { ...state, selectedPupilIds: sole ? [] : [pupilId], selectedPupilId: sole ? null : pupilId };
}

export function selectAllInClass(state, classId) {
  const classroom = getClassById(state, classId);
  if (!classroom) return state;
  return { ...state, selectedPupilIds: classroom.pupils.map((pupil) => pupil.id) };
}

// Whole-class selection is a reversible action: the first call selects every
// pupil of the active class, the second clears the selection.
export function toggleClassSelection(state, classId) {
  const classroom = getClassById(state, classId);
  if (!classroom) return state;
  const all = classroom.pupils.map((pupil) => pupil.id);
  const allSelected = all.length > 0 && all.every((id) => state.selectedPupilIds.includes(id));
  return { ...state, selectedPupilIds: allSelected ? [] : all, selectedPupilId: allSelected ? null : state.selectedPupilId };
}

export function clearSelection(state) {
  if (state.selectedPupilIds.length === 0 && !state.selectedPupilId) return state;
  // The focused pupil is part of the selection: leaving it set kept the console
  // pointing at a hero that is no longer selected.
  return { ...state, selectedPupilIds: [], selectedPupilId: null };
}

export function updateCosmetics(state, pupilId, changes) {
  if (!isRecord(changes)) return state;
  return mapPupil(state, pupilId, (pupil) => {
    const next = { ...pupil };
    let changed = false;
    for (const [type, itemId] of Object.entries(changes)) {
      const item = getShopItem(itemId);
      if (item?.type === type && type !== "bespoke" && isItemOwned(pupil, item.id) && next[cosmeticField(type)] !== item.id) {
        next[cosmeticField(type)] = item.id;
        changed = true;
      }
    }
    return changed ? next : pupil;
  });
}

export function awardMoney(state, pupilIds, amount, reason = "Money") {
  const moneyAmount = nonNegativeInteger(amount, 0);
  if (moneyAmount <= 0 || pupilIds.length === 0) return state;
  const idSet = existingPupilIds(state, pupilIds);
  if (!idSet.size) return state;
  const nextState = {
    ...state,
    classes: state.classes.map((classroom) => ({
      ...classroom,
      pupils: classroom.pupils.map((pupil) => (
        idSet.has(pupil.id) ? { ...pupil, money: Math.min(MAX_COUNTER, pupil.money + moneyAmount) } : pupil
      ))
    }))
  };
  return appendEvent(nextState, { type: "money", pupilIds: [...idSet], amount: Math.floor(moneyAmount), reason });
}

export function purchaseItem(state, pupilId, itemId, note = "") {
  const pupil = getPupilById(state, pupilId);
  const item = getShopItem(itemId);
  if (!pupil || !item || !canBuyItem(pupil, item)) return state;

  if (item.type === "bespoke") {
    const text = cleanName(note, MAX_ORDER_NOTE_LENGTH);
    const nextState = mapPupil(state, pupilId, (current) => {
      const customOrders = Array.isArray(current.customOrders) ? [...current.customOrders] : [];
      customOrders.push({
        id: cryptoId(),
        orderedAt: new Date().toISOString(),
        note: text || "Custom Item",
        cost: item.price
      });
      return {
        ...current,
        money: current.money - item.price,
        ownedItems: [...new Set([...current.ownedItems, item.id])],
        customOrders: customOrders.slice(-MAX_CUSTOM_ORDERS)
      };
    });
    return appendEvent(nextState, {
      type: "bespoke_order",
      pupilIds: [pupilId],
      amount: -item.price,
      reason: text ? `Sur-mesure order: "${text}"` : "Sur-mesure item ordered"
    });
  }

  const nextState = mapPupil(state, pupilId, (current) => ({
    ...current,
    money: current.money - item.price,
    ownedItems: [...new Set([...current.ownedItems, item.id])],
    [cosmeticField(item.type)]: item.id
  }));
  return appendEvent(nextState, { type: "purchase", pupilIds: [pupilId], amount: -item.price, reason: `Bought ${item.name}` });
}

export function getShopItem(itemId) {
  return SHOP_ITEMS.find((item) => item.id === itemId) || null;
}

export function getShopItems(type) {
  return SHOP_ITEMS.filter((item) => item.type === type);
}

export function isItemOwned(pupil, itemId) {
  return pupil.ownedItems.includes(itemId);
}

export function canBuyItem(pupil, item) {
  if (item.type !== "bespoke" && isItemOwned(pupil, item.id)) return false;
  return pupil.level >= item.minLevel && pupil.money >= item.price;
}

export function getClassById(state, classId) {
  return state.classes.find((classroom) => classroom.id === classId) || null;
}

export function getPupilById(state, pupilId) {
  for (const classroom of state.classes) {
    const pupil = classroom.pupils.find((candidate) => candidate.id === pupilId);
    if (pupil) return pupil;
  }
  return null;
}

export function getCurrentClass(state) {
  return getClassById(state, state.activeClassId) || state.classes[0];
}

// Level 1 -> 2 costs 1000 XP, then each level costs 200 XP more than the previous one.
export const XP_FIRST_LEVEL = 1000;
export const XP_LEVEL_STEP = 200;

export function xpNeededForLevel(level) {
  return XP_FIRST_LEVEL + Math.max(0, level - 1) * XP_LEVEL_STEP;
}

export function xpProgress(pupil) {
  const needed = xpNeededForLevel(pupil.level);
  return {
    current: pupil.xp,
    needed,
    percent: Math.min(100, Math.round((pupil.xp / needed) * 100))
  };
}

export function getUnlockedSkins(level) {
  return SKINS.filter((skin) => skin.minLevel <= level);
}

export function getRewardsForLevel(level) {
  const rewards = SHOP_ITEMS.filter((item) => item.minLevel === level).map((item) =>
    item.type === "title" ? `${item.name} title` : item.type === "hairColor" ? `${item.name} hair color` : item.type === "eyeColor" ? `${item.name} eye color` : item.name
  );
  if (level > 1) rewards.push("HP restored");
  return rewards;
}

export function getRewardsBetween(previousLevel, nextLevel) {
  if (nextLevel <= previousLevel) return [];
  // Only catalogue milestones matter; do not walk thousands of empty levels.
  const levels = [...new Set(SHOP_ITEMS.map(item => item.minLevel))]
    .filter(level => level > previousLevel && level <= nextLevel)
    .sort((a, b) => a - b);
  return [...new Set([...levels.flatMap(getRewardsForLevel), ...(nextLevel > 1 ? ["HP restored"] : [])])];
}

export function getNextReward(level) {
  const upcomingLevels = SHOP_ITEMS.map((item) => item.minLevel).filter((minLevel) => minLevel > level);
  if (!upcomingLevels.length) return null;
  const nextLevel = Math.min(...upcomingLevels);
  return { level: nextLevel, rewards: getRewardsForLevel(nextLevel) };
}

export function isEliminated(pupil) {
  return pupil.hp <= 0;
}

/* Class ranking: experience decides, never money. Heroes on the same level
 * share a rank (dense ranking); within a rank, more XP comes first. */
export function rankPupils(pupils) {
  const sorted = [...pupils].sort((a, b) =>
    b.level - a.level || b.xp - a.xp || a.name.localeCompare(b.name));
  const tiers = [];
  for (const pupil of sorted) {
    const last = tiers[tiers.length - 1];
    if (last && last.level === pupil.level) last.pupils.push(pupil);
    else tiers.push({ rank: tiers.length + 1, level: pupil.level, pupils: [pupil] });
  }
  return tiers;
}

const SAMPLE_TONES = ["light", "medium", "tan", "brown", "dark"];

function samplePupils(prefix, entries) {
  return entries.map(([name, gender], index) =>
    normalizePupil({
      id: `${prefix}-${index + 1}`,
      name,
      hp: 5,
      maxHp: 5,
      xp: index * 120,
      level: 1,
      skin: "starter",
      title: "rookie",
      gender,
      skinTone: SAMPLE_TONES[index % SAMPLE_TONES.length]
    })
  );
}

function normalizePupil(source) {
  const pupil = migrateLegacyItems(source);
  const level = Math.max(1, nonNegativeInteger(pupil.level, 1));
  const maxHp = Math.min(MAX_HEARTS, Math.max(1, nonNegativeInteger(pupil.maxHp, 5)));
  const skin = SKINS.some((item) => item.id === pupil.skin) ? pupil.skin : "starter";
  const title = TITLES.some((item) => item.id === pupil.title) ? pupil.title : "rookie";
  const hat = HATS.some((item) => item.id === pupil.hat) ? pupil.hat : "no-hat";
  const weapon = WEAPONS.some((item) => item.id === pupil.weapon) ? pupil.weapon : "no-weapon";
  const shield = SHIELDS.some((item) => item.id === pupil.shield) ? pupil.shield : "no-shield";
  const shoes = SHOES.some((item) => item.id === pupil.shoes) ? pupil.shoes : "classic-shoes";
  const gender = pupil.gender === "girl" ? "girl" : "boy";
  const skinTone = SKIN_TONES.some((tone) => tone.id === pupil.skinTone) ? pupil.skinTone : "light";
  const defaultHair = gender === "girl" ? "long" : "short";
  const hair = HAIRS.some((item) => item.id === pupil.hair) ? pupil.hair : defaultHair;
  const hairColor = HAIR_COLORS.some((item) => item.id === pupil.hairColor) ? pupil.hairColor : "brown-hair";
  const eyeColor = EYE_COLORS.some((item) => item.id === pupil.eyeColor) ? pupil.eyeColor : "brown-eyes";
  const accessory = ACCESSORIES.some((item) => item.id === pupil.accessory) ? pupil.accessory : "no-accessory";
  const pet = PETS.some((item) => item.id === pupil.pet) ? pupil.pet : "no-pet";
  const starterItems = SHOP_ITEMS.filter((item) => item.price === 0).map((item) => item.id);
  const ownedItems = [...new Set([
    ...starterItems,
    skin,
    title,
    hat,
    weapon,
    shield,
    shoes,
    hair,
    hairColor,
    eyeColor,
    accessory,
    pet,
    skinTone,
    ...(Array.isArray(pupil.ownedItems) ? pupil.ownedItems.filter((id) => getShopItem(id)) : [])
  ])];
  const customOrders = Array.isArray(pupil.customOrders)
    ? pupil.customOrders
      .filter((order) => order && typeof order === "object")
      .slice(-MAX_CUSTOM_ORDERS)
      .map((order) => ({
        id: String(order.id || cryptoId()),
        orderedAt: Number.isNaN(Date.parse(order.orderedAt)) ? new Date().toISOString() : order.orderedAt,
        note: cleanName(order.note, MAX_ORDER_NOTE_LENGTH) || "Custom Item",
        cost: nonNegativeInteger(order.cost, 100)
      }))
    : [];
  return {
    id: String(pupil.id || cryptoId()),
    name: cleanName(pupil.name) || "New hero",
    hp: clamp(nonNegativeInteger(pupil.hp, maxHp), 0, maxHp),
    maxHp,
    xp: nonNegativeInteger(pupil.xp, 0),
    level,
    money: nonNegativeInteger(pupil.money ?? pupil.coins, 0),
    ownedItems,
    customOrders,
    skin,
    title,
    hat: ownedItems.includes(hat) ? hat : "no-hat",
    weapon: ownedItems.includes(weapon) ? weapon : "no-weapon",
    shield: ownedItems.includes(shield) ? shield : "no-shield",
    shoes: ownedItems.includes(shoes) ? shoes : "classic-shoes",
    gender,
    skinTone: ownedItems.includes(skinTone) ? skinTone : "light",
    face: "smile",
    hair: ownedItems.includes(hair) ? hair : defaultHair,
    hairColor: ownedItems.includes(hairColor) ? hairColor : "brown-hair",
    eyeColor: ownedItems.includes(eyeColor) ? eyeColor : "brown-eyes",
    accessory: ownedItems.includes(accessory) ? accessory : "no-accessory",
    pet: ownedItems.includes(pet) ? pet : "no-pet",
    lastLevelUpAt: pupil.lastLevelUpAt || null
  };
}

function migrateLegacyItems(pupil) {
  const rename = (id) => RENAMED_ITEMS[id] || id;
  const retired = (id) => Object.hasOwn(RETIRED_ITEMS, id);
  const next = { ...pupil };
  if (Array.isArray(pupil.ownedItems)) {
    const owned = [...new Set(pupil.ownedItems.map(rename))];
    const refund = owned.filter(retired).reduce((sum, id) => sum + RETIRED_ITEMS[id], 0);
    next.ownedItems = owned.filter((id) => !retired(id));
    if (refund) next.money = Math.min(MAX_COUNTER, nonNegativeInteger(pupil.money ?? pupil.coins, 0) + refund);
  }
  next.hat = rename(pupil.hat);
  if (MOVED_TO_ACCESSORIES.has(pupil.hat)) {
    // Eyewear leaves the hat slot; it is worn as the accessory unless the
    // pupil already chose one.
    if (!pupil.accessory || pupil.accessory === "no-accessory") next.accessory = pupil.hat;
    next.hat = "no-hat";
  }
  return next;
}

function applyXp(pupil, amount) {
  const total = Math.min(MAX_COUNTER, pupil.xp + amount);
  // Costs form an arithmetic series. Binary search avoids a potentially huge
  // per-level loop for imported counters or large teacher awards.
  const cost = count => count * xpNeededForLevel(pupil.level) + (XP_LEVEL_STEP / 2) * count * (count - 1);
  let low = 0;
  let high = Math.floor(total / xpNeededForLevel(pupil.level)) + 1;
  while (high - low > 1) {
    const mid = Math.floor((low + high) / 2);
    if (cost(mid) <= total) low = mid;
    else high = mid;
  }
  const xp = total - cost(low);
  const level = pupil.level + low;
  const didLevelUp = low > 0;

  return {
    ...pupil,
    xp,
    level,
    hp: didLevelUp ? pupil.maxHp : pupil.hp,
    lastLevelUpAt: didLevelUp ? new Date().toISOString() : pupil.lastLevelUpAt
  };
}

// Inventory category names differ from two persisted field names.
export function cosmeticField(type) {
  if (type === "outfit") return "skin";
  if (type === "tone") return "skinTone";
  return type;
}

function updateClass(state, classId, updater) {
  if (!getClassById(state, classId)) return state;
  return {
    ...state,
    classes: state.classes.map((classroom) =>
      classroom.id === classId ? updater(classroom) : classroom
    )
  };
}

function mapPupil(state, pupilId, updater) {
  let changed = false;
  const classes = state.classes.map(classroom => {
    let classChanged = false;
    const pupils = classroom.pupils.map(pupil => {
      const next = pupil.id === pupilId ? updater(pupil) : pupil;
      if (next !== pupil) classChanged = changed = true;
      return next;
    });
    return classChanged ? { ...classroom, pupils } : classroom;
  });
  return changed ? { ...state, classes } : state;
}

function existingPupilIds(state, ids) {
  return new Set(ids.filter(id => getPupilById(state, id)));
}

function appendEvent(state, event) {
  return {
    ...state,
    events: [
      {
        id: cryptoId(),
        at: new Date().toISOString(),
        ...event
      },
      ...state.events
    ].slice(0, 80)
  };
}

function normalizeEvent(event) {
  const amount = Number(event.amount);
  return {
    id: String(event.id || cryptoId()),
    at: Number.isNaN(Date.parse(event.at)) ? new Date().toISOString() : String(event.at),
    type: String(event.type || "event"),
    pupilIds: Array.isArray(event.pupilIds) ? event.pupilIds.map(String) : [],
    amount: Number.isFinite(amount) ? amount : 0,
    reason: String(event.reason || "Activity")
  };
}

function nonNegativeInteger(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed <= MAX_COUNTER ? Math.max(0, Math.floor(parsed)) : fallback;
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function cryptoId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `id-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
