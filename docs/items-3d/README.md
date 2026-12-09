# Equipment and character pipeline

The live game is built from **`assets/character-stylized/catalogue.glb`**, not
the older equipment catalogue; browsers download its runtime build,
`catalogue.runtime.glb` (see [Delivering the runtime catalogue](#delivering-the-runtime-catalogue)).
`assets/items-3d/catalogue.{blend,glb}` remains the authoring and
regression-test reference. All of them are checked in through Git LFS.
Their current cache revisions live in `src/items-3d-model.mjs`; do not copy those
version strings into another source of truth.

## Ownership

| Source | Responsibility |
| --- | --- |
| `src/domain.mjs` | Item IDs, prices, unlock levels and saved inventory |
| `src/items-3d-model.mjs` | Serializable looks, palettes, model URLs and visibility |
| `src/items-3d-viewer.mjs` | Three.js renderer, lighting, framing and export |
| `tools/build-items-3d.py` | Source import, fitting and catalogue generation |
| `tools/optimize-catalogue.mjs` | Runtime catalogue the browser downloads, derived from the stylized one |
| `tools/blender/headwear.py` | Hats, crowns, helmet and glasses; straw plait maps |
| `tools/blender/build_extra_hairs.py` | Ponytail, Twin Braids, Long Braid and Royal Hair sources |
| `tools/blender/hair_drape.py` | Long cuts laid over the clothes, per back-fit group |
| `tools/blender/held_items.py` | Weapon/shield geometry and grip transforms |
| `tools/blender/arm_pose.py`, `fist_model.py` | Bent weapon arms and closed hands |
| `tools/blender/human_ears.py`, `human_ear_model.py` | Ear separation, skull closure and sculpted ears |
| `tools/blender/refit_body_shapes.py` | Protected body-shape deformation fields |
| `tools/blender/catalogue_hygiene.py` | Export clean-up: empty pieces, UV sets, culling, shared images, unique materials |
| `tools/blender/triangle_budget.py`, `triangle_budget.mjs` | Export-time, error-bounded simplification of dense pieces |
| `tools/render-equipment-previews.py` | Product-only shots and fallback portraits |
| `tools/finalize-equipment-previews.py` | Uniform thumbnail framing and WebP output |

The game catalogue includes outfits, hats, hair, colors, accessories, weapons,
shields, pets, skin tones and titles. Read exact contents from `domain.mjs`.
Do not infer game availability from geometry alone: some source variants exist
only for authoring or compatibility. Pets have a separate catalogue and pipeline
in `tools/build-pets.py` and `assets/pets/`.

## Running the workshop

```sh
npm ci
npm run build:items-3d
npm run dev:items-3d
```

Open **http://127.0.0.1:5201/items-3d.html**. This read-only server needs no
accounts or classroom data. `PORT` changes its listener port. The workshop loads
the runtime catalogue, like the game; it can inspect an explicit base instead,
for example the Blender export with
`items-3d.html?model=/assets/character-stylized/catalogue.glb`.

Categories can be tried independently of purchase requirements. Validated look
IDs are stored in the share URL. Export can include the equipped character or
equipment only; unrelated variants are filtered out. The SVG comparison is a
workshop reference, not the live game renderer. Models are static, without an
animation rig. Rotation is opt-in; fallback posters remain usable without WebGL.

## Rebuilding geometry

Use **Blender 5.2** for the current authoring pipeline. Some older workshop
notes describe Blender 4.5; they do not establish current build compatibility.
Python image-processing scripts additionally need Pillow; specialist import or
background-removal tools may have their own dependencies listed in docstrings.
Ordinary app work does not require rebuilding models.

Run from the repository root. The builder reads the welded bodies and their
anchor contract in place from `assets/characters-base/{boy,girl}-medium.glb` and
`manifest.json`; `assets/items-3d/sources/provenance.json` pins their SHA-256 and
the build stops if one of them drifts. Do not re-export them to fix a derived
outfit; after a reviewed change of the bases, update the pins deliberately.
The workshop's reference download link serves these same two GLBs. A GLB that
Blender exported with extra scenes can be reduced to its default scene with
`python3 tools/prune-glb-scenes.py FILE...`: kept accessors and images stay
byte for byte, and the file is replaced atomically.

```sh
# Authoring/test catalogue.
HAIR_ITEMS=short,long,medium-cut,curly,spiky,bun \
  blender -b --factory-startup --python-exit-code 1 --python tools/build-items-3d.py

# The stylized catalogue actually loaded by the live game.
STYLIZED=1 HAIR_ITEMS=short,long,medium-cut,curly,spiky,bun \
  blender -b --factory-startup --python-exit-code 1 --python tools/build-items-3d.py
```

Keep the explicit hair list: the builder supports additional experimental
families that should not silently return to the shipped catalogue. Bald needs
no hair mesh. `SKIP_CATALOGUE_RENDER=1` skips the catalogue poster render;
`STYLIZED_OUT` selects an alternate stylized output directory for isolated review.
Inspect changes there before replacing delivered assets.

On Flatpak installations use `flatpak run --cwd="$PWD" org.blender.Blender`
instead of `blender` and an absolute `--python "$PWD/tools/..."` path. The
export step also runs Node.js (see [Triangle budget](#triangle-budget)): run
`npm ci` first, and add `--env=NODE="$(command -v node)"` when Node.js is
neither on the Flatpak's `PATH` nor installed through nvm.

### Previews and bundles

```sh
blender -b assets/items-3d/catalogue.blend --python-exit-code 1 \
  --python tools/render-equipment-previews.py
python3 tools/finalize-equipment-previews.py
npm run build:runtime-catalogue
npm run build:items-3d
npm run build:odyssey
npm run check
```

The preview renderer and finalizer share `EQUIPMENT_PREVIEWS_DIR` (default: a
`class-odyssey-equipment-previews` directory under the system temp directory).
Set the same override for both commands. The renderer also reads the stylized
catalogue for live fallback portraits. `--portraits-only` limits both scripts
to portraits; the renderer receives script arguments after Blender's `--`.

`previews/manifest.json` binds product images to the catalogue SHA-256. Geometry
changes require new previews, not merely a cache-version bump. The finalizer
fits item silhouettes into 84% of a square frame; `--normalize-only` reframes
existing WebPs without a Blender render. It overwrites those derived images.

Generated files in `assets/items-3d/web/` and `assets/odyssey/` must not be edited
by hand. Their sources are under `src/`; rebuild from merged source after a
conflict. Invalidate catalogue/portrait revisions when visible geometry changes.

## Delivering the runtime catalogue

The Blender export is several hundred megabytes and thousands of parts, and the
game downloads the whole catalogue to show any hero. Browsers therefore load
`assets/character-stylized/catalogue.runtime.glb` (`RUNTIME_CATALOGUE_URL`),
which `tools/optimize-catalogue.mjs` derives from `catalogue.glb`:

```sh
npm run build:runtime-catalogue
node --test tests/catalogue-runtime.test.mjs
```

Run it after every rebuild of the stylized catalogue, before the bundles and
`npm run check`; commit both outputs through Git LFS. The test fails while the
runtime file was built from another `catalogue.glb` (it records the source
SHA-256), so a stale delivery cannot go unnoticed.

What the command does, without changing what any look shows:

- Root mesh nodes with the same visibility extras (`RUNTIME_KEYS`: everything
  `visiblePart()` and the head framing read) merge into one node with one
  primitive per material. Nodes keep only the extras all their parts share. A
  part that is identical, at the same place, in several such groups is stored
  once and referenced by each group's node.
- Positions sit on one 16-bit grid for the whole catalogue
  (`KHR_mesh_quantization`): every node gets the same dequantizing translation
  and uniform scale, so seams between parts stay closed and the largest
  displacement is about 0.016 mm. Normals are 10-bit octahedral; texture
  coordinates are 16-bit in [0, 1] and filtered floats otherwise.
- All streams are `EXT_meshopt_compression` encoded and decoded again with the
  three.js decoder before anything is written. Identical images and texture
  entries are shared; vertex streams no material reads (`COLOR_1`,
  `COLOR_2`, `TEXCOORD_1`) are dropped. Materials, their names and extras are
  copied unchanged, so hair, eye and skin tinting work as before.
- A Brotli copy, `catalogue.runtime.glb.br`, goes next to it.

`createItemsViewer()` requires an explicit `modelURL` and decodes with three.js's
`MeshoptDecoder`, a WebAssembly module: the pages that show a hero allow
`'wasm-unsafe-eval'` in their Content-Security-Policy (`server/static.mjs`).
Exports of the equipped hero carry `KHR_mesh_quantization`, which Blender and
three.js import.

`server/static.mjs` sends `catalogue.runtime.glb.br` to browsers that accept
Brotli once it has checked, in the background, that the copy decodes to the
current GLB; until then, or without the copy, the plain file goes out and the
reverse proxy compresses it (`deploy/vps/*.caddy` adds `model/gltf-binary` to
`encode`). Each representation has its own `ETag`, so 304 and Range keep
working.

The Blender export stays the source of truth: the Blender tools
(`build-pets*.py`, `render-hair-sheet.py`, …) import it, the geometry tests read
its extras and attachment matrices, and the runtime catalogue is regenerated from
it. Never edit the runtime file by hand, and do not import it into Blender as a
source.

## Geometry contracts

### Coordinates and source integrity

- Meters; Blender Z-up, facing −Y; glTF Y-up, facing +Z; feet at the origin.
- Source pose: arms lowered 82° from T, elbows bent 8°, fingers 10°, palms toward
  thighs. Equipped weapon arms may use an additional derived bent pose.
- Import sanitization keeps the active default scene, remaps nodes and discards
  unused skins/animations; it must not alter original geometry/texture BIN bytes.
- Source manifests record hashes, pose and anatomical anchors. Current anchors
  are `hat_seat`, `grip_right`, `grip_left`, `wrist_left` and `back`.
- Per-persona `headFits` maps the authored template onto each source head. Do
  not substitute the obsolete fixed `hat-seat` coordinates from early studies.
- `attachment_origin`, `attachment_quaternion` and `template_to_character`
  preserve the measured source-frame contract in glTF coordinates.

### Part selection and outfits

`shop_slot`, `shop_id`, `fit_persona`, `hat_fit` and other part properties drive
`visiblePart()` in `items-3d-model.mjs`. Item IDs must match the domain catalogue.
Validate every addition on **both** personas, not just the default character.

Outfits fit measured anatomical surfaces rather than arbitrary ellipses.
`split_footwear` separates persistent boots (`core_part: boots`) from trousers.
A `coversLegs` outfit hides trousers and supplies its own legs; boots remain.
The source has no skin under the trousers, so hiding them without replacement
leaves holes. Capes drape from the collar, widening past shoulders/arms; fittings
and ornaments use surface projection rather than detached fixed coordinates.
Horizontal rays (`surface_path`) cannot reach the top of a shoulder: the Bard's
baldric, one strap from the left hip over the right shoulder seam down the back
with both ends under the belt, is laid on the tunic's outer surface by rays cast
from outside the body (`bard_gear`), across its whole width.

### Heads, hair and ears

Approved heads and hair normals are protected above 1.455 m during body-shape
passes. See the [refit guide](../characters-refit/README.md) and frozen face tests.

Hair families share authored geometry across both characters, transformed through
the measured hat seat. `open`, `covered` and `crowned` variants fit different
headwear; helmets hide hair. Normal/roughness maps and vertex shade differences
must survive runtime recoloring. The sculpted short cut uses measured skull
and ear contours (`tools/blender/sculpt_straight_short.py`), not generic clipping.

One `covered` cut serves every covered hat, so all of them keep the template
opening. `headwear.tuck_under_opening` holds the cut `TUCK_MARGIN` inside that
opening from the lowest hat edge (`TUCK_TOP`, the Santa cuff) up to the cut
plane, easing in below it, so no lock comes through a wall, band or brim. A new
covered hat with a lower edge or a wall more than the margin thick needs that
fit revised. The explorer goggles sit `GOGGLES_FORWARD` off the brow and their
nose strap leaves each cup just behind its bezel, so every shipped fringe passes
behind the lenses, bezels and bridge; their head strap follows the skull and
runs under longer hair at the sides and back.

Default ears are sculpted human ears. Source elf ears are a separate accessory.
Before separating source ears, `cap_openings` closes the original skin boundary with a plain skin
texel. Otherwise a smaller ear exposes an open head or a textured patch.

Nearby hair strands can carry `ear_fit: human|elf`. `split_ear_variants` duplicates
only changed faces; the rest of the cut stays shared. `EAR_ACCESSORIES` selects
the correct ear/hair variant. The human short cut is built with `EAR_SHAPE=human`.
Long hair retains its tucked temple/back strands; do not cut them twice.

`tools/blender/build_extra_hairs.py` writes the Ponytail, Twin Braids, Long Braid
and Royal Hair sources into `assets/characters-refit/hair/`; `EXTRA_HAIRS` picks a
subset and `HAIR_OUT` writes elsewhere for review. Its plaits are three
lens-section strands whose lobes stay proportional to the braid width. Objects
named `hair pin`, `hair pearl` and `hair gem` keep gold, pearl and sapphire
finishes whatever hair colour is chosen.

Twin Braids, Long Braid and Royal Hair (`hair_drape.CUTS`) lie over the clothes.
Per character, `tools/blender/hair_drape.py` measures the outfits of each
back-fit group along the body normals and lifts the hair just outside the
outermost one, as one smooth field so locks keep their volume. Locks that the
two groups move differently ship once per group (`back_fit: close|cape`),
chosen by `backFit()` from `SNUG_BACKS` like the bow's quiver; the rest of the
cut stays shared. A new bulky outfit only needs a rebuild to be cleared.

Hair import tools require explicit sources: set `BRAID_SOURCE` to the delivered
FBX for `tools/port-braid-cut.py`, and pass an archive after `--` to
`tools/port-medium-cut.py`. Original external archives are not included.
`tools/render-hair-sheet.py` uses the current checkout's stylized catalogue;
`HAIR_REVIEW_DIR` overrides its temporary render directory.

### Held items and materials

`hold_items()` runs after skin fitting. Open hands and closed SDF fists are
separate persona parts; fists grip a standard 2.7 cm handle. Weapon forearms
have straight and 78° bent variants, including sleeves and closed cut edges.
`visiblePart()` switches hands/arms from `look.weapon` / `look.shield`.

Weapons use `grip_frame('weapon') @ BLADE_TO_GRIP`; shields use the corresponding
shield frame. New handles align with +Z in blade space. Reuse the grip rather
than moving a weapon independently until it looks correct for one character.
`ARM_POSES` in `held_items.py` and `STAFF_WEAPONS` in `items-3d-model.mjs` must
list the same `staff` items (staff, lantern, spear, bow, spellbook); the rest are
held `ready`. A hanging item (lantern, spellbook) is drawn plumb against world up
measured in staff-pose blade space.

Pieces a weapon carries elsewhere (the bow's quiver) come from `BACK` and ride
the `back` anchor (`part: back`, `attachment: back`). They ship once per
`BACK_FITS` seat: `close` on a plain tunic, `cape` out over any cape, hood or
mantle. `backFit()` picks the seat from the outfit (`SNUG_BACKS`); shop previews
and thumbnails use `close`.

Skin and eye colors are runtime material changes, not separate meshes. The
viewer multiplies medium skin albedo by the selected tone ratio; fists, ears,
neck and body must share that response. Preserve the material naming contract.

### Triangle budget

`triangle_budget.fit()` runs first among the export-time passes, once every
piece is fitted, split and posed. Dense pieces (200 triangles or more of hair,
outfits, hats, accessories, weapons, shields, shoes, fists and the human ears)
go to `triangle_budget.mjs`, which simplifies them with meshoptimizer (a dev
dependency) and keeps a result only if its surface stays within 0.3 mm of the
original both ways, with shading normals within 20°, texture coordinates within
0.01 (materials that read an image) and vertex colours within 0.05 (materials
that read them). The deviation is measured on removed vertices and on points
spread over every changed original triangle and every new triangle: 1 mm apart
everywhere, then 0.25 mm apart wherever the coarse look came within 0.1 mm of
the limit, and kept 30 µm under it for what lies between the points. Where a
limit breaks, the removed vertices there are kept and the piece is simplified
again; a flap folded flat counts as a break. Simplification only removes
vertices: kept corners keep their
exact positions, UVs, colours and normals, the latter written back as free
custom normals (a float `custom_normal` corner attribute). Borders another piece
shares (ear, hat and back variants, the hair fill, bent sleeves) and
non-manifold edges are locked, so split pieces still meet exactly. Bodies,
heads, eyes, open hands and the delivered elf ears are never touched; identical
pieces are solved once.

`TRIANGLE_BUDGET=off` skips the pass; `TRIANGLE_BUDGET_REPORT=<file>` writes the
triangles and measured deviations of every piece. Node.js is taken from `NODE`,
the `PATH`, then nvm. The pass adds about three minutes to a full build, on one
worker thread per core (`TRIANGLE_BUDGET_WORKERS` caps them). The 0.3 mm bound
is what keeps hair close to its delivered density: its crumpled sheets leave
little to remove.

### Export hygiene

`catalogue_hygiene.before_export()` runs just before the glTF export. It deletes
mesh objects without a polygon, so neither `catalogue.blend` nor the GLB carries
empty pieces. A mesh without UV map whose material samples an image gets the
tunics' woven projection; otherwise the exporter writes a second copy of that
material under the same name with an invalid `texCoord: -1`. Backface culling
(glTF `doubleSided: false`) is enabled only for materials whose every exported
mesh is closed, consistently wound and encloses a positive volume in each
shell; capes, skirts, hair, lashes and other open surfaces stay double-sided.

`after_export()` then rewrites the GLB: identical images and identical
(image, sampler) textures are merged, opaque RGBA PNGs read only through colour
slots are stored as RGB (pixels checked unchanged), and material names are made
unique: identical copies merge, different ones are numbered `#2`, `#3`. Accessor
bytes are copied unchanged; the build stops if one differs. `manifest.json`
`parts` counts the exported mesh nodes per `shop_slot:shop_id` (`exported_parts`).

## Verification and provenance

- `tests/items-3d.test.mjs`: real GLBs, source integrity, geometry, attachment
  matrices, visibility combinations and export filters. Its export-hygiene and
  fit guards read both catalogues; `CATALOGUE_HYGIENE_DIRS=assets/<review>,...`
  points them at review builds. Its triangle budget caps the heaviest look
  (every outfit, both personas, the three arm poses, default haircut) at
  380 000 triangles and each pair of human ears at 4 500, on the live catalogue;
  `TRIANGLE_BUDGET_DIRS` points it at review builds.
- `tests/approved-faces.test.mjs`: frozen face hashes and protected normals.
- `tests/equipment-previews.test.mjs`: preview hashes, framing and current looks.
- `tests/pets.test.mjs`: pet catalogue and live integration.
- `tests/catalogue-runtime.test.mjs`: runtime catalogue against its source, per
  visibility group (triangles, bounds, normals, texture coordinates, extras) and
  look by look (outfits × personas × held items, haircuts × hats × ears, shop
  previews, item-only exports).
- Browser: both personas, headwear × hair × ear combinations, skin/eye colors,
  equipped weapon/shield, shop product-only preview, purchase → dressing → updated
  portrait, export, fallback/retry, desktop and mobile layouts.

Passing tests does not prove that every possible outfit is collision-free.
Inspect changed geometry from front, side and back before shipping it.

Keep source attribution, hashes and adaptations in the asset provenance files.
Existing records identify Nintendo / The Models Resource — Trikeboy for source
bodies and retain the source hero-shield attribution. Some supplied hair archives
have no embedded author/license; their hashes do not establish reuse rights.
Do not remove these warnings or infer a license from repository visibility.
