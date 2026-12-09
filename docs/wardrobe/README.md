# Le vestiaire 3D — Noa & Mila

**http://localhost:5199/assets/wardrobe/index.html**

La démo permet de choisir Noa ou Mila, une tenue et des accessoires, puis
d’examiner et d’exporter la combinaison réellement affichée.

## Ce qui est disponible

- **Personnages :** Noa, cheveux châtains courts et yeux ambrés ; Mila, carré
  auburn et yeux verts. Le visage et les oreilles sont adaptés pour chaque version.
  Chacun a son propre corps, celui du jeu, dans la pose du jeu : bras abaissés de
  82° depuis la pose T, coudes fléchis de 8°, doigts de 10°.
- **Tenues :** Essentiel, Éclaireur, Voyageur. Le gilet sans manches, les poches et
  le foulard sont de la géométrie séparée, pas uniquement une modification de couleur.
- **Couleurs du haut essentiel :** Sauge, Brume, Sable.
- **Objet de ceinture :** aucun, sacoche (devant de la hanche gauche) ou lanterne
  (devant de la hanche droite), sur une même ceinture, à l’écart des mains.
- **Dos :** sac à dos activable indépendamment, posé sur le haut ou sur le gilet.
- **Vues :** face, trois quarts, dos, tenue et visage ; rotation ou glissement horizontal.
- **Export :** GLB ne contenant que le personnage et les pièces visibles.

## Construction

La morphologie source provient des archives Nintendo/Trikeboy référencées dans
le premier lien Sketchfab fourni. Les deux personnages sont des adaptations
visuelles pour ce prototype : coiffures remplacées, palettes et traits modifiés,
habits et accessoires ajoutés. Les sources et crédits sont accessibles dans
la page et dans `assets/wardrobe/provenance.json`.

Les fichiers source `.dae` ont été importés via le MCP Blender ; ces archives ne
sont pas dans le dépôt. `assets/wardrobe/wardrobe.blend` est donc la scène source :
`tools/blender/wardrobe.py` l’ouvre, refait tout ce qui dépend de la pose et du
corps, puis réécrit la scène, le GLB, les portraits et l’empreinte du build :

```sh
flatpak run --cwd="$PWD" org.blender.Blender -b "$PWD/assets/wardrobe/wardrobe.blend" \
  --factory-startup --python-exit-code 1 --python "$PWD/tools/blender/wardrobe.py"
```

`WARDROBE_OUT` écrit ailleurs (essai) ; `SKIP_WARDROBE_PORTRAITS` saute les rendus
Cycles. Le script :

1. garde la seule scène du vestiaire (les scènes « Petit aventurier » et « Scene »,
   copies sans usage, sont retirées) ;
2. pose le squelette source comme les bases du jeu (`build_base_characters.natural_pose`) :
   le corps, le pantalon et le haut de Noa sont alors ceux de
   `assets/characters-base/boy-medium.glb`, sommet pour sommet ;
3. donne à Mila le torse féminin du jeu : `rebuild_torso` de
   `tools/blender/refit_female_base.py`, la même fonction que le catalogue stylisé
   (écart nul avec la persona `female` de `assets/character-stylized/catalogue.glb`).
   Son haut suit le même champ, en mode vêtement, sur une subdivision plus légère ;
4. taille le gilet dans la cage du haut de Noa (les faces que les bras déforment ou
   frôlent sont retirées), pose les liserés, les détails du Voyageur, la ceinture, la
   sacoche, la lanterne et le sac à dos, puis reporte chaque pièce de Noa sur Mila par
   deux surfaces d’ajustement de même topologie (même triangle, même hauteur au-dessus
   du haut). Une pièce identique sur les deux corps n’existe qu’une fois ;
5. exporte une seule scène glTF, puis écrit les empreintes dans `provenance.json`.

Le GLB web contient une **pose statique évaluée**. La scène `.blend` conserve
le squelette source posé et les pièces éditables. Le fichier exporté par le
navigateur est également statique ; il ne constitue pas une animation ou un
personnage intégré au moteur du jeu.

Le `.blend` n’est plus l’entrée de `tools/blender/build_base_characters.py` : ce
script lisait la scène d’avant le rebasage (pose A, corps unique). Les bases du jeu
sont figées dans `assets/characters-base/`.

## Organisation

| Chemin | Usage |
| --- | --- |
| `assets/wardrobe/wardrobe.glb` | Toutes les pièces modulaires et leurs matériaux, une seule scène |
| `assets/wardrobe/wardrobe.blend` | Scène Blender éditable (source des builds) |
| `assets/wardrobe/*-portrait.webp` | Aperçus de secours rendus dans Blender |
| `assets/wardrobe/provenance.json` | Sources, corps du jeu suivis, empreintes du dernier build |
| `src/wardrobe-viewer.mjs` | Moteur 3D, sélection de géométrie, angles et export |
| `src/wardrobe.mjs` | Contrôles du vestiaire et état du look |
| `src/wardrobe.css` | Présentation du vestiaire |
| `tools/blender/neutral_link.py` | Préparation des sources, du haut et de la pose (premier build) |
| `tools/blender/wardrobe.py` | Personnages, pose du jeu, habits, objets, ajustement et export |
| `tests/wardrobe.test.mjs` | Gardes : scène unique, corps du jeu, ajustements, visibilité |

## Contrat de visibilité

Les propriétés des objets Blender sont exportées dans les `extras` glTF.
`visiblePiece()` (`src/wardrobe-viewer.mjs`) les lit pour afficher un seul
personnage, une seule tenue, un objet éventuel et le sac à dos. Les changements
ne téléchargent pas de nouveau modèle.

| Propriété | Valeurs | Règle |
| --- | --- | --- |
| `wardrobe_slot` | `core`, `gender`, `outfit`, `item`, `pack` | `core` est toujours visible ; `pack` suit l’interrupteur |
| `wardrobe_variant` | `all`, `male`/`female`, `base`/`explorer`/`traveller`, `satchel`/`lantern`, `on` | `|` sépare plusieurs valeurs (`satchel\|lantern` pour la ceinture, `base\|explorer\|traveller` pour le haut) |
| `wardrobe_persona` | `male`, `female` | pièce ajustée à un seul corps ; absente = partagée |
| `wardrobe_outfit` | tenues séparées par `\|` | ajustement du sac : `base\|traveller` (sur le haut), `explorer` (sur le gilet) |
| `wardrobe_outfit_tints` | `{explorer, traveller}` → `{name, color, roughness}` | teintes du haut unique de chaque corps hors Essentiel |

Les corps (`Skin__Mt_Upper_Skin`) sont dans le slot `gender`. La teinture Sauge,
Brume, Sable ne pilote que le matériau `Dye • Base cotton`, montré en Essentiel.

## Lancer / reconstruire le navigateur

```sh
npm run build:wardrobe
npm run lab
```

Le serveur existant écoute sur `0.0.0.0:5199` (`PORT` pour un autre port). Le build
élimine seulement ses anciens chunks JavaScript générés. Le module d’export glTF est
chargé à la demande.

## Vérifications effectuées (2026-12-07)

- `tests/wardrobe.test.mjs` : une scène, toutes les pièces étiquetées ; corps de Noa
  égal à la base du jeu, corps de Mila distinct (poitrine plus marquée), pose de
  0,58 m de large ; aucun triangle dégénéré ni géométrie dupliquée ; une ceinture
  partagée ; un haut par corps ; les 36 combinaisons ; sac à 0–3 mm du dos ; aucune
  traversée des sangles, du sac, des détails du Voyageur, de la ceinture, de la sacoche
  et de la lanterne dans le corps ou les habits.
- Navigateur : les 36 combinaisons affichent le nombre de pièces attendu, sans erreur
  JavaScript ; teinture limitée à Essentiel ; export Mila / Éclaireur / lanterne /
  sac à dos : 37 pièces, toutes de Mila.
- Limites connues : sous l’aisselle, le gilet et son liseré touchent l’intérieur du
  bras (masqué par le bras) ; comme avant le rebasage, le carré et les mèches de Mila
  entrent dans le haut aux épaules et passent sur le haut des sangles du sac.
