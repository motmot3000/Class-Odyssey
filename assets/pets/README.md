# Familiers — Pets

Neuf familiers sculptés et adaptés depuis les archives fournies :

| Item | Source | Adaptation | Boutique |
| --- | --- | --- | --- |
| `meadow-rabbit` | `descriptive-text-of-rabbit (1).zip`, GLB | Tout petit lapin crème assis (30 cm), yeux noisette, sans foulard | Niveau 1, 10 pièces |
| `fripouille` | `3d-modelling-my-cat-fripouille.zip`, FBX et textures | Pelage roux/blanc, sans foulard | Niveau 3, 40 pièces |
| `pocket-turtle` | `tortoise-realistic-stylized-animal-character.zip`, FBX et textures 4K (`tools/build-pocket-turtle.py`) | Tortue en marche gardée comme un animal (~0,47 m, tête levée, plastron décollé du sol, pattes écailleuses) : couleur, relief et occlusion cuits depuis le modèle de 51 000 triangles, carapace fauve et brune un peu réchauffée, yeux sombres brillants avec reflet | Niveau 4, 50 pièces |
| `ranger-dog` | `dog.zip`, GLB | Labrador sable, sans foulard | Niveau 5, 50 pièces |
| `snow-owl` | `owl-sculpt.zip`, FBX (`tools/build-pets-sculpted.py`) | Chouette des neiges **perchée sur l’épaule gauche** (branche retirée), plumage blanc strié peint, yeux dorés, bec ardoise, serres ocre agrippées à l’épaule | Niveau 6, 70 pièces |
| `scarlet-parrot` | `parrot.zip`, Blender | Ara écarlate **perché sur l’épaule gauche**, près de l’oreille sans la toucher (≈1,6 cm chez Noa, 2,2 cm chez Mila). Pattes visibles sur le dessus de l’épaule : chaque semelle est ajustée à la surface réelle (toutes tenues), griffes agrippées, queue posée dans le dos sans la traverser | Niveau 7, 50 pièces |
| `forest-fox` | `fox-idle.zip`, GLB (`tools/build-pets-sculpted.py`) | Renard roux debout au pelage peint, regard doux aux grands yeux noisette ronds à reflets, sans foulard, queue touffue à pointe blanche | Niveau 8, 90 pièces |
| `starry-dragon` | `starry-skies-dragon.zip`, OBJ et texture | Palette turquoise/corail/or conservée ; visage de jeu : grands yeux ronds dorés cerclés de sombre, pupilles ovales, reflets, fin contour de paupières, petite crête dorée | Niveau 10, 100 pièces |
| `royal-pony` | `armored-horse.zip`, DAE et textures (`tools/build-pets-sculpted.py`) | Cheval royal au visage dégagé : chanfrein réduit à un frontal en écu cerclé d'or (médaillon gravé conservé), yeux de cheval modélisés d'après l'anatomie et des photos de référence (amande horizontale à coin avant pointu et coin arrière arrondi, iris brun foncé à pupille horizontale et corps noirs, paupière supérieure charnue avec pli sous l'arcade, bords de paupières sombres et humides, peau sombre autour de l'œil, caroncule rose-brun au coin avant, frange de cils, reflet de fenêtre), encolure en acier gravé or, caparaçon cramoisi et or, selle acajou, boucles laiton et queue sculptée | Niveau 15, 150 pièces |

La silhouette et les textures proviennent des modèles fournis. Le dragon garde
ses ailes, ses cornes et le plumet de sa queue ; sa tête et ses yeux sont remaniés.
Les familiers restent naturels, sans foulard ni accessoire superflu autour du cou.
Pose statique sans rig ni animation, notamment pour le lapin ; les familiers
sont placés au sol à côté du héros (sauf le perroquet, sur l’épaule) et partagés entre les deux personnages.
Un seul familier peut être équipé ; `no-pet` le retire gratuitement.

`catalogue.glb` est chargé avec le catalogue du héros par le viewer commun.
Les miniatures se trouvent dans `assets/items-3d/previews/items/`. Les sources,
leurs empreintes, les dimensions et les budgets géométriques sont consignés
dans `manifest.json`. Les archives originales ne sont pas copiées au dépôt.

## Reconstruction

Depuis la racine du projet, avec Blender 5.2 :

```bash
flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
  --python-exit-code 1 --python "$PWD/tools/build-pets.py" -- \
  /chemin/3d-modelling-my-cat-fripouille.zip /chemin/dog.zip \
  /chemin/starry-skies-dragon.zip "/chemin/descriptive-text-of-rabbit (1).zip" \
  /chemin/parrot.zip
flatpak run --cwd="$PWD" org.blender.Blender -b --factory-startup \
  --python-exit-code 1 --python "$PWD/tools/build-pets-sculpted.py" -- \
  /chemin/owl-sculpt.zip /chemin/fox-idle.zip /chemin/armored-horse.zip \
  /chemin/tortoise-realistic-stylized-animal-character.zip
npm run build:odyssey
npm run build:items-3d
npm run check
```

Le script reconstruit le GLB, les miniatures WebP et leurs manifestes. Chaque
script n’exporte que la scène active (`use_active_scene`) : l’import du catalogue
recrée toutes ses scènes glTF, et les sept scènes vides accumulées ainsi ont été
retirées le 2026-12-07 (`tools/prune-glb-scenes.py`, familiers inchangés). Après
une reconstruction générale des miniatures d’équipement, le relancer pour
réinscrire les familiers dans le manifeste commun. Incrémenter `PETS_REVISION`
dans `src/items-3d-model.mjs` et `REVISION` dans le script si leur aspect change.
