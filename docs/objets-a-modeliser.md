# Objets à modéliser — backlog & workflow

Ce fichier est le point d'entrée pour déléguer la modélisation d'un nouvel
item : « modélise la tenue de pirate », « modélise la hache », « modélise le
cheval ». Un agent lit ce document, choisit le pipeline concerné (§ Workflow),
cherche des exemples (§ Sources), produit les assets et les intègre à
l'application, puis incrémente les révisions.

Style cible : médiéval-fantastique accueillant, silhouettes lisibles, matières
mates, sans mascotte enfantine ni chibi ni violence sombre
([PRODUCT.md](../PRODUCT.md)). Détails de construction :
[docs/items-3d/DESIGN.md](items-3d/DESIGN.md) et
[docs/items-3d/README.md](items-3d/README.md).

---

## 1. Backlog validé

Niveaux et prix sont des suggestions dans la continuité de la boutique actuelle
(une tenue par niveau jusqu'au niveau 10, prix croissants) ; ils se discutent
avant intégration.

### 1.1 Armes (main droite / bras gauche) — pipeline A

| # | Item | Slot | Niv. | Prix | Notes |
|---|------|------|------|------|-------|
| 1 | ~~Hache~~ *(fait, `battle-axe`)* | weapon | 4 | 40 | Hache à barbe : manche de chêne, tête d'acier au tranchant poli tourné vers l'avant, pose `ready` |
| 2 | ~~Arc~~ *(fait, `hunting-bow`)* | weapon | 6 | 65 | Arc recourbé tenu droit (pose `staff`), corde côté corps ; carquois sur l'ancre `back` en deux assises (`back_fit` : `close` sur tunique, `cape` par-dessus cape, capuche ou mante) |
| 3 | ~~Marteau~~ *(fait, `war-hammer`)* | weapon | 7 | 80 | Marteau de guerre à deux faces, bande de bronze, attelles rivetées, pose `ready` |
| 4 | ~~Lance~~ *(fait, `knight-spear`)* | weapon | 8 | 95 | Lance posée au sol (pose `staff`), lame en feuille, bagues d'or, sans fanion |
| 5 | ~~Sceptre~~ *(fait, `royal-scepter`)* | weapon | 10 | 110 | Or, rubis, saphirs et perles de `gold-crown` (finitions partagées), globe de saphir sous une croix pattée, pose `ready` |
| 6 | ~~Lanterne~~ *(fait, `lore-lantern`, `stylized-v11`)* | weapon | 5 | 50 | Modélisée (potence en fer forgé + lanterne hexagonale vitrail ambre), intégrée en boutique |
| 7 | ~~Grimoire~~ *(fait, `spell-grimoire`)* | weapon | 5 | 50 | Livre bordeaux porté par sa sangle, pendu d'aplomb sous le poing (pose `staff`), médaillon à joyau lumineux |

### 1.1b Boucliers (bras gauche) — pipeline A (`SOURCED`, `stylized-v17`)

Sept nouveaux boucliers fournis, retouchés et harmonisés dans Blender (`tools/prepare-sourced-shields.py` → `assets/items-3d/sources/held/*.glb`), montés sur l'avant-bras gauche (`grip_left`, poignée + sangle) pour étaler la progression jusqu'au niveau 15 (en complément de `wooden-shield` niv. 2, `knight-shield` niv. 6 et `hero-shield` niv. 10) :

| # | Item | ID | Niv. | Prix | Notes |
|---|------|----|------|------|-------|
| 1 | ~~Bouclier Stop~~ *(fait)* | `stop-shield` | 3 | 30 | Panneau STOP octogonal nettoyé, bandes de fer rivetées au dos (`scrap-shield.zip`) |
| 2 | ~~Bouclier de police~~ *(fait)* | `police-shield` | 5 | 50 | Bouclier tactique bleu marine compact (0,31 × 0,56 m) à visière et insigne doré, porté sur l'avant-bras gauche (`riot-shield.zip`) |
| 3 | ~~Bouclier romain~~ *(fait)* | `roman-shield` | 8 | 50 | Scutum incurvé cramoisi à ailes dorées et umbo métallique (`scutum.zip`) |
| 4 | ~~Bouclier viking~~ *(fait)* | `viking-shield` | 9 | 70 | Bouclier rond en chêne sombre aux deux dragons dorés et rebord de cuivre, décimé de 613k à 14,7k tris (`viking-shield-copper.zip`) |
| 5 | ~~Bouclier américain~~ *(fait)* | `american-shield` | 12 | 100 | Bouclier rond étoilé rouge, argent et bleu en alliage satiné nettoyé (`captain-america-shield(1).zip`) |
| 6 | ~~Bouclier du dragon~~ *(fait)* | `dragon-shield` | 7 | 50 | Écu d'acier bleui à deux dragons dorés et soleil lumineux (`dragon-shield.zip`) |
| 7 | ~~Bouclier de cristal~~ *(fait)* | `crystal-shield` | 13 | 150 | Bouclier incurvé doré serti de cristal émeraude lumineux (`skyrim-glass-shield.zip`) |

### 1.2 Animaux / familiers — pipeline B *(fait, `pets-v17`, 9 familiers, sans foulards)*

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | ~~Tortue~~ *(refaite, `pocket-turtle`, `pets-v16`)* | 4 | 50 | Nouveau modèle `tortoise-realistic-stylized-animal-character.zip` : tortue en marche (~0,47 m, tête levée, plastron décollé du sol), couleur, relief et occlusion cuits depuis la source, carapace fauve et brune, yeux brillants avec reflet |
| 2 | ~~Chouette~~ *(refait, `snow-owl`, `pets-v12`)* | 6 | 70 | Sculptée depuis `owl-sculpt.zip` (sans branche), agrandie et perchée sur l'épaule gauche (`mount: 'shoulder'`), plumage blanc strié peint, yeux dorés, bec ardoise et serres ocre |
| 3 | ~~Renard~~ *(refait, `forest-fox`, `pets-v14`)* | 8 | 90 | Adapté depuis `fox-idle.zip` (~0,46 m), pelage roux peint, regard doux aux grands yeux noisette ronds à reflets, sans foulard, queue touffue à pointe blanche |
| 4 | ~~Cheval royal~~ *(refait, `royal-pony`, `pets-v17`)* | 15 | 150 | Adapté depuis `armored-horse.zip` (~1,21 m), visage dégagé (chanfrein réduit à un frontal en écu cerclé d'or), yeux de cheval modélisés d'après l'anatomie (iris brun foncé à pupille horizontale et corps noirs, paupière charnue avec pli, bords humides, caroncule, cils, reflet), encolure d'acier gravé or, caparaçon cramoisi et or, selle acajou, boucles laiton et queue sculptée |

### 1.3 Tenues — pipeline C *(fait, `stylized-v15`, niveaux 3 à 15 + accessoire `pirate-eyepatch`)*

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | ~~Maillot de foot~~ *(fait, `soccer-kit`, `stylized-v12`)* | 9 | 100 | Maillot bleu royal n° 10 (manches courtes, col V, blason), short blanc rayé bleu, chaussettes montantes (`coversLegs: true`) |
| 2 | ~~Érudit~~ *(retravaillé le 2026-12-07, bandoulière retirée le 2026-12-08, `scholar`)* | 3 | 45 | Robe universitaire bordeaux, étole bordée d'or d'un seul tenant autour du cou, boutons dorés, sacoche à livres et parchemin (`coversLegs: true`) |
| 3 | ~~Robe classe~~ *(retirée le 2026-12-08, `classy-dress` ; acheteurs remboursés)* | — | — | — |
| 4 | ~~Pirate~~ *(retravaillé le 2026-12-07, `pirate` + accessoire `pirate-eyepatch` niv. 5 / 35)* | 5 | 60 | Chemise crème lacée, gilet bleu marine galonné d'or (dos complet, emmanchures arrondies, bretelles d'épaule), ceinture écarlate nouée à pans plats, baudrier de cuir (`coversLegs: true`) |
| 5 | ~~Druide~~ *(retravaillé le 2026-12-07, `druid`)* | 6 | 50 | Robe mousse sous une double cape de feuilles pointues, capuche, vigne brodée, amulette émeraude sur disque sculpté, ceinture de lianes et serpe dorée (`coversLegs: true`) |
| 6 | ~~Costard~~ *(retiré le 2026-12-07, `suit` : le smoking suffit ; acheteurs remboursés)* | — | — | — |
| 7 | ~~Viking~~ *(fait, `viking`, `stylized-v15`)* | 8 | 70 | Pelisse de loup sur les épaules, baudrier croisé clouté, médaillon bronze et lanières aux mollets (`coversLegs: true`) |
| 8 | ~~Smoking~~ *(retravaillé le 2026-12-07, `tuxedo`)* | 10 | 100 | Veste de smoking (col châle satin, un bouton, basques presque fermées), chemise à plastron plissé et boutons d'onyx, nœud papillon en satin noir, pantalon droit à bande satinée (`coversLegs: true`) |
| 9 | ~~Samouraï~~ *(refait le 2026-12-07, `samurai`)* | 12 | 100 | Dō laqué noir à lames et mon doré, watagami, grandes sode et kusazuri lacés de soie écarlate avec hishinui, agemaki dans le dos, col de kimono, hakama indigo plissé, kote et suneate à attelles (`coversLegs: true`) |
| 10 | ~~Robe de soirée~~ *(retirée le 2026-12-07, `evening-gown` ; acheteurs remboursés)* | — | — | — |
| 11 | ~~Grand Archmage~~ *(retravaillé le 2026-12-07, `grand-archmage`)* | 11 | 100 | Robe améthyste, étoles runiques, manteau étoilé à pointes dorées sous une capelette festonnée, haut col évasé à gemmes, cercle arcanique doré dans le dos, cristal de ceinture à chaînettes, ourlet étoilé (`coversLegs: true`) |
| 12 | ~~Prince / Princesse~~ *(retirée le 2026-12-07, `royal-heir` ; acheteurs remboursés)* | — | — | — |
| 13 | ~~King of Class Odyssey~~ *(ex-Souverain du Royaume, retravaillé le 2026-12-07, ID `realm-sovereign` conservé)* | 15 | 150 | Harnais de plates commun en finition dorée à filets d'acier bleui, soleil de rubis, fleurs de lys écarlates, manteau écarlate bordé d'hermine et mantelet d'hermine fermé par une chaîne (`coversLegs: true`) |

### 1.4 Chaussures — **catégorie `shoes`** *(fait, `stylized-v14`)*

Les bottes de base ont été détachées de `core` en `shoes:classic-shoes` (défaut
gratuit niveau 1), avec 8 paires déblocables du niveau 3 au niveau 12 montées
sur Noa et Mila (`tools/blender/footwear.py`).

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | ~~Chaussures classiques~~ *(fait, `classic-shoes`)* | 1 | 0 | Défaut gratuit (bottes de base détachées) |
| 2 | ~~Tongs~~ *(fait, `flip-flops`)* | 5 | 30 | Semelle turquoise/blanche, bride corail, pieds nus teintés |
| 3 | ~~Baskets~~ *(fait, `sneakers`)* | 7 | 50 | Baskets sportives blanches & bleu royal à lacets |
| 4 | ~~Bottes de pluie~~ *(fait, `rain-boots`)* | 8 | 60 | Bottes jaune brillant, semelle marine crantée, boucle |
| 5 | ~~Bottes~~ *(fait, `leather-boots`)* | 3 | 30 | Bottes mi-mollet cuir châtaigne à revers en daim |
| 6 | ~~Chaussures d'aventurier~~ *(fait, `adventurer-boots`)* | 5 | 50 | Bottines lacées à œillets laiton et semelle crantée |
| 7 | ~~Sandales gladiateur~~ *(fait, `gladiator-sandals`)* | 6 | 60 | Lanières cuir croisées sur le tibia, clous et boucles |
| 8 | ~~Chaussures classe~~ *(fait, `dress-shoes`)* | 8 | 80 | Richelieues noires vernies, trépointe acajou |
| 9 | ~~Bottes de cowboy~~ *(fait, `cowboy-boots`)* | 10 | 100 | Bout pointu acier, tige échancrée brodée or et éperons |

### 1.5 Peaux / marquages (catégorie `tone`)

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | Tatouages de runes | 7 | 60 | **Déjà dessiné en 2D** (`tattooed-skin`), retiré du catalogue |
| 2 | Peau dorée | 9 | 80 | **Déjà dessinée en 2D** (`golden-skin`), retirée du catalogue |
| 3 | Taches de rousseur | 1 | 0 | Naturel, se combine avec les 5 teints |
| 4 | Peinture de guerre | 5 | 45 | Traits de couleur sur les joues |

Attention : l'ancien `yakuza-tattoos` (2D) ne convient pas à un public 11-13
ans — s'il est repris, redessiner en motifs tribaux/runes.

### 1.6 Couleurs de cheveux

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | Violet | 4 | 30 | Cohérent avec les tenues mage |
| 2 | Rose | 4 | 30 | |
| 3 | Cuivre / orange | 3 | 25 | Entre rouge et blond |

### 1.7 Coiffures *(fait, 7 coupes 3D + Chauve ; trois coupes tressées retirées le 2026-12-08)*

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | ~~Queue de cheval~~ *(fait, `ponytail`, élastique replacé le 2026-12-08)* | 6 | 55 | Queue de cheval haute fluide, élastique doré serré à la base de la queue |
| 2 | ~~Couettes~~ *(retirée le 2026-12-08, `pigtails` ; acheteurs remboursés)* | — | — | — |
| 3 | ~~Tresse longue~~ *(retirée le 2026-12-08, `long-braid` ; acheteurs remboursés)* | — | — | — |
| 4 | ~~Coupe royale~~ *(retirée le 2026-12-08, `royal-hair` ; acheteurs remboursés)* | — | — | — |

### 1.7b Chapeau ajouté *(fait, `stylized-v16`)*

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | ~~Chapeau de paille~~ *(refait façon Luffy, `straw-hat`, `stylized-v19`)* | 12 | 85 | Calotte haute et ronde, large bandeau rouge avec recouvrement au dos, bord plat ondulé à bordure torsadée et brins effilochés ; rangs de paille tressée par textures (`straw-*.png`) |

### 1.8 Titres

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | Chasseur de mots | 9 | 90 | Comble le trou niveau 9 (actuellement 8 → 10) |
| 2 | Polyglotte | 8 | 85 | Thème anglais |
| 3 | Bon camarade | 2 | 20 | Valorise l'entraide (valeur produit) |
| 4 | Esprit d'équipe | 3 | 30 | Idem |

### 1.9 Yeux

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | Ambre / doré | 5 | 40 | Va avec peau dorée et dragon |
| 2 | Gris | 2 | 20 | Neutre manquant |

### 1.10 Chapeaux (slot `hat`)

Le slot `hat` existe déjà (`HATS` dans `src/domain.mjs` : béret, chapeau de mage, haut-de-forme,
heaume, couronne). Les couvre-chefs se construisent en pipeline C avec l'attache `hat_seat` et les
marges `headFits` (pas de flottement, pas de traversée de chevelure).

| # | Item | Niv. | Prix | Notes |
|---|------|------|------|-------|
| 1 | **Chapeau de paille de Luffy** | 6 | 70 | Demande de Thomas (2026-11-14). Chapeau de paille rond à large bord, bandeau rouge, sommet légèrement bombé ; référence One Piece, à styliser dans le ton médiéval-fantastique du catalogue (pas de reproduction d'un modèle sous copyright : géométrie originale, paille tressée mate). Doit rester lisible avec les 7 coupes de cheveux et sur les deux bases ; attention au bord large qui masque les yeux dans la vue Tête. |

---

## 2. Sources d'exemples (à consulter avant de modéliser de zéro)

- Flux Sketchfab (donné par l'enseignant) : <https://sketchfab.com/feed>
- Recherche filtrée « téléchargeable » :
  - Armes : <https://sketchfab.com/search?features=downloadable&q=stylized+medieval+weapon+pack&type=models>
  - Animaux : <https://sketchfab.com/search?features=downloadable&q=stylized+low+poly+animal&type=models>
  - Tenues/persos : <https://sketchfab.com/search?features=downloadable&q=stylized+outfit+low+poly&type=models>
- Autres sources libres : [poly.pizza](https://poly.pizza) (CC0),
  [kenney.nl](https://kenney.nl) (CC0), packs gratuits itch.io.

Exemples repérés (vérifier la licence avant tout usage) :

| Usage | Lien | Intérêt |
|-------|------|---------|
| Pack armes (hache, marteau, arc, lance, bouclier, carquois) | [Weapons Low Poly — Azuria](https://sketchfab.com/3d-models/weapons-low-poly-shield-axe-hammer-bow-spear-f19ef91889834d438e8ee90cf27e6ee8) | Jeu de stylisé low-poly cohérent, palette partagée |
| Pack armes médiévales | [Lowpoly Medieval Weapon Pack — Mongze](https://sketchfab.com/3d-models/lowpoly-medieval-weapon-pack-267dbe8a05ad4d50a7c0ff3cc28cbb5f) | Gratuit, ~350 tris par arme |
| Pack viking (hache, marteau, lance) | [Viking Weapon Pack](https://sketchfab.com/3d-models/viking-weapon-pack-low-poly-game-ready-43e24ec645814ea7b208d5819f11e5a3) | FBX/GLB/OBJ/Blender |
| Cheval | [Low Poly Horse — Ravenlilli](https://sketchfab.com/3d-models/low-poly-horse-482710cb9b0b4020a852ee709abd6cb9), [Stylized Horse — Riina Koivisto](https://sketchfab.com/3d-models/stylized-horse-183a31d34fb04f7aa66a979fa50cacf3) | Silhouette stylisée |
| Chouette, renard, animaux | [Stylized Animals — GameAssetsFin](https://sketchfab.com/MarkoJantti/collections/stylized-animals-8e3ea651d11f4e4c86d60d48c4048b0b) | Collection entière, même style |
| Pirate | [Stylized Pirate — JoshyClintoon](https://sketchfab.com/3d-models/stylized-pirate-193d614d8f2c4df9b58809c96ef92987) | Référence de silhouette |

**Règles de licence :** « téléchargeable » ne veut pas dire « libre d'usage ».
Privilégier CC0 / CC-BY (crédit obligatoire) / « free to use ». Écarter les
modèles payants, les mentions `NoAI` (interdisent l'usage comme entrée d'IA —
or nos adaptations passent par des agents) et toute licence ambiguë. Consigner
la source dans `provenance.json` (nom d'archive, SHA-256, auteur, licence,
adaptations) ; les archives originales ne sont **jamais** commitées (voir
[assets/pets/README.md](../assets/pets/README.md)).

---

## 3. Workflow d'un nouvel item (délégation agent)

### Étape 0 — Cadrer

Identifier : slot (`weapon`, `shield`, `hat`, `outfit`, `shoes`, `pet`,
`hair`, `hairColor`, `eyeColor`, `tone`, `accessory`, `title`), niveau/prix,
pipeline (A/B/C ci-dessous), et s'il existe déjà en 2D dans `src/avatar.mjs`
(raccourci de référence visuelle).

### Étape 1 — Chercher des exemples

Parcourir § Sources (Sketchfab, poly.pizza, kenney.nl). Si un modèle téléchargeable
avec licence compatible et style cohérent existe → **pipeline B (adaptation)**.
Sinon → **pipeline A ou C (procédural Blender)**, en utilisant les modèles
trouvés comme référence visuelle uniquement.

### Étape 2 — Modéliser / adapter

| Pipeline | Pour quoi | Où | Comment |
|----------|-----------|----|---------|
| **A — procédural** | armes, boucliers, objets tenus | `tools/blender/held_items.py` + `tools/build-items-3d.py` | Ajouter une fonction maker dans `BLADES`/`SHIELDS` (ou `SOURCED` pour un GLB fourni) ; matières mates (acier satiné, laiton brossé, bois, cuir châtain) ; lame au repos vers le bas |
| **B — adaptation** | animaux/familiers | `tools/build-pets.py` | Archive zip en argument (GLB/FBX/OBJ + textures) ; adapter : matières mates peintes, pose statique, pas de rig ni animation, visage de jeu si besoin (grands yeux ronds), échelle réelle (`heightMeters`), partagé garçon/fille |
| **C — procédural** | tenues, couvre-chefs | `tools/build-items-3d.py` | Volumes mesurés sur les bases `characters-base/boy-medium.glb` et `characters-base/girl-medium.glb` ; drapé des capes depuis le col ; `coversLegs` si la tenue apporte ses jambes |

Constantes de construction : mètres, Blender Z-up face -Y / glTF Y-up face +Z,
origine au sol, pose statique (bras 82° depuis T, coudes 8°, doigts 10°).
Budgets : ~2k–22k triangles selon l'item (voir les budgets dans
`assets/pets/manifest.json` et `assets/items-3d/manifest.json`).

### Étape 3 — Adapter garçon/fille

Tout item se monte sur **les deux** bases (personas `male`/`female`) :

- objets tenus : ancrages `grip_right`, `grip_left`, `wrist_left` (quaternions
  par main ; bouclier à l'extérieur de l'avant-bras gauche) ;
- objets dorsaux : `back` (arc, carquois, lanterne ?) ;
- couvre-chefs : `hat_seat` + marges `headFits` (pas de flottement, pas de
  coupe de cheveux traversée) ;
- tenues : `fit_persona`, `shop_slot`, `shop_id` ; pas d'intersection avec les
  cuisses ni les mains (cf. lanterne/livre dégagés) ;
- familiers : au sol près du héros (sauf monté épaule comme le perroquet),
  hauteurs cohérentes (lapin 0,30 m → dragon 0,70 m).

### Étape 4 — Intégrer au catalogue 3D

1. Reconstruire : commandes § 4.
2. Mettre à jour le manifeste (`assets/items-3d/manifest.json` ou
   `assets/pets/manifest.json`) : parties, triangles, bounds, `validation: PASS`.
3. Régénérer les miniatures (`assets/items-3d/previews/items/<id>.webp` + manifests).
4. Incrémenter les révisions : `CATALOGUE_REVISION` ou `PETS_REVISION` dans
   `src/items-3d-model.mjs`, et `APPEARANCE_REVISION` / `REVISION` dans les scripts.
5. Compléter la provenance (`provenance.json`, README du dossier d'assets).

### Étape 5 — Intégrer à l'application

1. `src/domain.mjs` : ajouter l'entrée dans le tableau du slot
   (`WEAPONS`, `PETS`, `SKINS` (tenues), `HATS`, `SHIELDS`, `HAIRS`,
   `HAIR_COLORS`, `EYE_COLORS`, `ACCESSORIES`, `SKIN_TONES`, `TITLES`) avec
   `{ id, name, minLevel, price, description }` — l'id doit matcher le nom de
   pièce du catalogue 3D.
2. `src/items-3d-model.mjs` : catégorie, palettes (`HAIR_PALETTE`,
   `SKIN_TONE_COLORS`…), révisions.
3. Nouvelle catégorie `shoes` : créer le slot dans `domain.mjs`,
   `items-3d-model.mjs` (CATEGORIES, `visiblePart`) et le viewer.
4. noms traduits si besoin : `src/i18n.mjs` / `src/i18n-extra.mjs`.

### Étape 6 — Tests et vérification

```sh
npm run build:items-3d
npm run build:odyssey
npm run check        # check-source + tests
npm test
```

Contrôle visuel dans le viewer (`items-3d.html?model=/assets/...`) : cinq vues,
rotation, **garçon et fille**, item essayé avec et sans chapeau/cheveux, pas
d'intersection, lisible en petite carte. Seules les preuves de ces commandes
permettent d'annoncer « terminé ».

---

## 4. Commandes utiles

```sh
# Catalogue complet d'équipements (pipeline A + C)
flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
  --python-exit-code 1 --python "$PWD/tools/build-items-3d.py"

# Base stylisée (live)
STYLIZED=1 HAIR_ITEMS=short,long,medium-cut,curly,spiky,bun \
  flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
  --python-exit-code 1 --python "$PWD/tools/build-items-3d.py"

# Familiers depuis des archives sources (pipeline B)
flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
  --python-exit-code 1 --python "$PWD/tools/build-pets.py" -- \
  /chemin/archives.zip ...

npm run build:items-3d && npm run build:odyssey && npm run check
```

Détails de reconstruction : [assets/pets/README.md](../assets/pets/README.md) et
[docs/items-3d/README.md](items-3d/README.md#reconstruction-blender).

---

## 5. Format de tâche déléguée

> **Modélise la tenue de pirate** — voir `docs/objets-a-modeliser.md` § 1.3 (ligne
> Pirate) et § 3. Pipeline C. Cherche d'abord des exemples (§ 2), sinon modélise
> en procédural dans le style du catalogue. Garçon/fille, manifeste, previews,
> entrée `domain.mjs`, révisions, `npm run check` au final.

L'agent rapporte : source retenue (et licence) ou « procédural », révisions
incrémentées, résultats des commandes de § 6, et toute décision de style
(écart au DESIGN.md).
