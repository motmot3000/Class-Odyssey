# Héros neutre — source du vestiaire

`assets/neutral-hero/` garde l’étape de préparation de la morphologie source
(Nintendo / The Models Resource — Trikeboy) avant le vestiaire : corps, tête,
cheveux d’origine, pantalon, haut uni et squelette de 122 os. Aucune page ne
charge ces modèles ; `tools/blender/prepare_base_textures.py` et
`prepare_refined_surfaces.py` réutilisent seulement les textures de `textures/`.

| Fichier | Contenu |
| --- | --- |
| `neutral-hero.blend` | Scène éditable, squelette conservé en pose détendue |
| `neutral-tpose.glb` | Pose de repos du squelette : la T-pose, bras à l’horizontale (1,84 m d’envergure) |
| `neutral-hero.glb` | Pose détendue, bras abaissés de 52° (1,28 m d’envergure) |
| `neutral-portrait.png` | Rendu Cycles de la scène |

Les deux GLB sont des maillages skinnés sur une seule scène glTF, 1,79 m de haut,
pieds à y = 0 une fois le skinning appliqué. Leurs sommets sont rangés sous le
nœud `Armature`, tourné de 180° autour de X : un lecteur qui applique cette
rotation au lieu des articulations (ce que la spécification glTF exclut pour un
maillage skinné) voit la tête sous le sol. three.js les place correctement.

## Réexporter

`neutral_link.export_models()` écrit les deux fichiers de la scène active. Sans
animation, l’exportateur glTF de Blender écrit la pose de repos du squelette :
la pose détendue est donc exportée avec `export_rest_position_armature=False`.
Jusqu’au 2026-12-07, les deux fichiers étaient identiques (deux T-poses) et
contenaient aussi le « Petit aventurier » et le cube de démarrage dans des
scènes jamais affichées.

```sh
flatpak run --cwd="$PWD" org.blender.Blender -b "$PWD/assets/neutral-hero/neutral-hero.blend" \
  --factory-startup --python-exit-code 1 --python-expr "
import sys, bpy; sys.path.insert(0, bpy.path.abspath('//../../tools/blender')); import neutral_link as n
bpy.context.window.scene = bpy.data.scenes['Link • neutral base study']
n.character = bpy.data.collections['Neutral Link • source geometry and plain clothing']
n.rig = bpy.data.objects['Armature']; n.export_models()"
```

Avec Blender 5.3, cette commande reproduit les deux GLB livrés à l’octet près.
La reconstruction complète depuis les archives d’origine passe par
`prepare_imports()`, `make_shirt()`, `studio()` puis `export()`, qui enregistre
aussi la scène et lance le portrait.
