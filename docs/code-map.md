# Class Odyssey code map

## Start here

- `main` is the only active integration branch. Feature branches and forks submit pull requests to `main`; old versions are archived as tags, not maintained branches. GitHub integration does not automatically deploy the live site.
- Start with the [documentation index](README.md), [contribution guide](../CONTRIBUTING.md) and [game rules](game-rules.md).
- `npm run dev:app` starts the app/API and may choose another port if the configured one is occupied. `npm run dev` starts the app on 5180 and the 3D workshop on 5201, and takes the next free port when one is busy: `tools/dev-all.mjs` prints the real addresses (the workshop's "launch the app" button still targets 5180).
- Retrieve Git LFS objects before testing. See [installation](getting-started.md) and the [asset-rights inventory](assets-and-licenses.md); model availability does not imply an open-source asset license.
- `npm run check` parses authored JavaScript and Python, then runs the test suite. It requires Node.js and Python, but not Blender.
- `npm test` runs only the automated JavaScript/HTTP tests.

## Runtime layers

| Area | Files | Responsibility |
| --- | --- | --- |
| Application coordinator | `src/app.mjs` | Routes, action/form registries, transient UI state, undo and optimistic synchronization |
| Game rules and catalogue | `src/domain.mjs` | Pure state transitions, XP, HP, inventory, purchases and import migration |
| Persisted shape | `src/state-schema.mjs` | Shared browser/API validation; no DOM or filesystem dependency |
| Authentication client | `src/session.mjs`, `src/api.mjs` | Session tokens, bounded API calls, offline verifier and account-bound teacher unlock |
| Password contract | `src/password-policy.mjs` | Shared password length bounds for server validation, client validation and HTML forms |
| Screens | `src/views/` | Escaped HTML; the active game screens live in `odyssey.mjs` |
| Shared UI and languages | `src/ui.mjs`, `src/i18n*.mjs` | Icons, titles, stats and keyed FR/EN copy |
| HTTP routes | `server/server.mjs` | Authentication, request validation, per-client rate limits (trust-proxy aware), account caps and revision conflict responses |
| Disk persistence | `server/api.mjs` | Password hashing, token index, atomic writes and backup recovery |
| Public files | `server/static.mjs` | Allowlisted paths, symlink checks, correct 404 responses and streamed assets |

`src/views/odyssey.mjs` is the only live classroom/hero renderer; the replaced legacy `board.mjs` / `student.mjs` views and base-character dialog have been removed. `src/avatar.mjs` retains the vector renderer used by workshops and shared stat icons; do not mistake it for the source of current 3D portraits.

## A state change, end to end

1. A delegated click or form submission reaches an `ACTIONS`/`FORMS` handler in `app.mjs`.
2. A domain function returns a new state; invalid/no-op operations return the original state.
3. `commit()` records undo history and writes the account-scoped local cache before scheduling a server save.
4. The API accepts a `PUT /api/state` only when its revision matches the stored revision. A successful write increments the revision; a stale write receives **409**, never an automatic overwrite.
5. If offline or conflicted, the dirty local copy stays available. Explicit conflict recovery archives that copy before loading the server version.

The main route is a single `#class` space. Pupils can view characters and use
the Dressing and Shop. Navigation follows one hierarchy — **Class → Hero sheet
→ Dressing / Shop** — where Dressing and Shop return to the hero through the
same top-left control, and the hero sheet returns to the class. The teacher
console is a native dialog, reached through the fixed right-edge tab and
password verification. Its non-modal panel is docked on the right, so the
class remains interactive. Folding it preserves the thirty-minute grant;
adding a pupil temporarily opens a child form and returns to the console.
Individual selection is singular; **Whole class** is a reversible selection
toggle, and rewards always target the visible selection.

The class board has three layouts (`BOARD_LAYOUTS` in `src/views/odyssey.mjs`):
**grid** (large cards, `renderRuneCard`), **list** (compact long labels,
`renderHeroRow`) and **ranking** (podium then pyramid tiers, `renderRanking`).
They share the same card helpers (hit area, hearts, coins, XP bar, level seal),
so pick/select behaviour is identical. Ranking order comes from the pure
`rankPupils()` in `src/domain.mjs`: dense rank by level, XP inside a rank,
money ignored.

The browser teacher gate is a classroom interaction safeguard, not a separate server identity for pupils. The API authenticates the account token; admin routes additionally require the admin role. Unlock state is bound to its account and expires thirty minutes after password verification. It lives only in the page's memory and only a checked password (or the account creation that just set it) opens it, so it cannot be forged from browser storage; a reload or a new tab asks for the password again. Offline, five wrong passwords in a row pause the local check for five minutes. Folding/reopening does not extend this deadline. Explicit locking or sign-out revokes it immediately. No countdown is shown: `enforceTeacherLock()` in `app.mjs` checks the grant every second and re-renders once when it lapses, so an open console falls back to the password screen.

Every asynchronous result must check its captured account/token before touching state. In particular, imports, saves and password checks must not act on a newly signed-in account. The server rechecks sessions after receiving request bodies because a token may have been revoked while a body was arriving.

## 3D and previews

- `src/items-3d-model.mjs`: serializable looks, catalogue revision, slot/persona visibility and share-link validation.
- `src/items-3d-viewer.mjs`: Three.js renderer, framing, item isolation, lighting, export and GPU disposal.
- `src/odyssey-viewer.mjs`: small adapter between the game screens and the catalogue viewer.
- `src/odyssey-runtime.mjs`: owns the one visible canvas and moves it between current view hosts.
- `src/shared-resource.mjs`: shared in-flight loading with generation-based reset. A late result after a retry is disposed, not mounted.
- `src/portrait-runtime.mjs`: serialized jobs through the shared viewer, a 160-entry in-memory LRU cache and up to 48 persisted portraits. Equal looks share a job.
- `src/portrait-image.mjs`: transparent-margin detection and full-silhouette image framing.
- `src/equipment-previews.mjs`: HTML for current-model portraits, item-only thumbnails and non-3D swatches.

The shop previews **only the selected product**. The workshop renders the hero's equipped look. A preview does not buy/equip an item. Titles come from `pupil.title`, never from the outfit or hair colour.

Earned titles form a five-step prestige ladder (`titleTierOf`): the tier decides the
title colour, ornament, glow and the `.title-halo` / `.title-emblem` backdrop behind
the character. Tier 1 is neutral; the top tier adds gold rays and a title-specific
emblem. `titleBackdropAttributes(pupil)` is applied to every character dais (class
cards and the hero sheet), and the character always renders above the backdrop.

Two different lifetime checks matter: **host identity** prevents mounting into an old screen; **resource generation** prevents an obsolete load from replacing a retried viewer. Keep both.

## Sources versus generated files

Do not hand-edit minified files in `assets/odyssey/` or `assets/items-3d/web/`:

```sh
npm run build:items-3d
npm run build:odyssey
```

The equipment build removes obsolete, known generated chunk filenames only
after a successful build. The entry file and its lazy imports come from the
same esbuild output graph; unrelated files are not pruned.

For geometry, `tools/build-items-3d.py` imports immutable source characters, fits clothing/armour to anatomical contours and emits `catalogue.blend`, `catalogue.glb` and its manifest. `tools/render-equipment-previews.py` renders product-only images and portraits; `tools/finalize-equipment-previews.py` produces WebP files. See [the equipment pipeline](items-3d/README.md) for commands and Blender/Pillow requirements.

The base characters' faces, skin and starter outfit come from the refit revision: `tools/prepare_refit_textures.py` authors `assets/characters-refit/textures`, the catalogue build re-sculpts the frontal face bowl and applies the approved `Douce` expression and reference-eye maps, and drops the starter collar. `tools/freeze_approved_faces.py` keeps the frozen snapshots in `assets/characters-approved/faces-v1`. The current catalogue is defined by `SHOP_ITEMS` in `src/domain.mjs`, not by the older study documents: it includes weapons, shields, pets, eye colours, and the shared haircuts `short`, `long`, `medium-cut`, `bald`, `curly` (displayed as Braid), `spiky` and `bun`. There is one paid outfit per level up to 10 (Bard 1 … Horse Keeper 10), plus the free starter outfit. Outfits above Ranger hide the delivered trousers (`coversLegs`, `core_part`) while the boots stay. Tattoo skins and Golden Skin are removed. See [the refit revision](characters-refit/README.md) for the construction history, not an authoritative current shop list.

Skin tone is applied at runtime: one medium albedo is baked and `src/items-3d-viewer.mjs` multiplies the `base_skin_map` / `skin_plain` materials by the tone ratio from `SKIN_TONE_COLORS` (`src/items-3d-model.mjs`). The tone field rides in the look (`tone`), so portraits, the dressing and the shop all agree. Faces are paused (empty category); tattoo skins and Golden Skin are removed.

The anatomical anchor contract is preserved. `tools/blender/refit_body_shapes.py` defines the validated athletic silhouettes; the catalogue build applies its `v1` then `v2` fields to the body, trousers and every fitted outfit, protecting everything above 1.455 m so the approved head and hair normals are copied verbatim. `tests/items-3d.test.mjs` asserts the shipped bodies match `assets/character-detail-study/*-athletic.glb` vertex for vertex, and `tests/approved-faces.test.mjs` guards the frozen face snapshot hashes. Generated preview manifests bind images to the catalogue SHA-256, so rebuild previews after geometry changes.

The character, surface, wardrobe and item workshops are development tools. Their experiments are not automatically the game's live renderer.

## Checks that protect behavior

- Domain tests: progression, purchase ownership, import shape, numeric bounds and no-op behavior.
- HTTP tests: account isolation, revisions, backups, request limits, token revocation and public-file boundaries.
- Session tests: wrong-password versus expired-session handling, cross-account protection and offline behavior.
- Shared-resource tests: late loads/rejections after reset and retry/disposal behavior.
- 3D tests: source geometry, attachment matrices, model slot selection, waist seams and thumbnail integrity.
- Interface/i18n tests: title identity, escaping, FR/EN rendering and unchanged Rules text.

For browser smoke tests use an isolated `DATA_DIR`. Check login/unlock, shop → purchase → workshop → updated portrait, Rules, admin, both themes and mobile. Do not reset real classroom data as part of a test.

The file-backed API assumes one Node.js writer per data directory. Synchronous state/index writes serialize mutations within that process; multiple server processes would require a database or explicit cross-process locking.

## Persisted compatibility contracts

The product is Class Odyssey. Historical `classquest` identifiers are deliberately retained: renaming them without a migration would orphan caches or interrupt auth. The early scripts in `index.html` repeat theme/session/language keys to avoid a flash before ES modules load; keep those values aligned with their owning modules.

| Key / identifier | Owner | What it preserves |
| --- | --- | --- |
| `classquest:v1:<account>` and `:dirty` | `domain.mjs`, `app.mjs` | Cached state, including unsynced edits |
| `classquest:v1:<account>:conflict:<timestamp>` | `app.mjs` | Archived local conflict copies |
| `classquest:session` | `session.mjs`, `index.html` | Session and offline verifier |
| `classquest:adult` | `session.mjs` | Legacy teacher grant: never read, removed on lock |
| `classodyssey:board-layout` | `app.mjs` | Device class layout (`grid`, `list`, `ranking`) |
| `classquest:theme` | `app.mjs`, `index.html`, `gamification.mjs` | Device theme preference |
| `classquest.lang` and `classquest.lang:<account>` | `i18n.mjs`, `app.mjs`, `index.html` | Device/account language preference |
| `classquest:student` and account-suffixed forms | `app.mjs` | Device-local selected hero |
| `classquest.portrait-cache.v1` | `portrait-runtime.mjs` | Regenerable portrait cache |
| `classquest:teacher-recovery` (sessionStorage) | `app.mjs` | In-progress Google teacher recovery |
| `classquest_oauth` (cookie) | `server/google.mjs` | In-progress OAuth state |
| `classodyssey_bind` (cookie) | `server/server.mjs`, `server/api.mjs` | HttpOnly half of a session; sessions without it predate the cookie |

`normalizePupil()` also migrates historical cosmetic IDs (`RENAMED_ITEMS`, `MOVED_TO_ACCESSORIES`) and restores free starter inventory. Do not remove that compatibility logic because an old identifier is absent from today's shop. A formerly free item that becomes paid needs an explicit one-off migration, not repeated removal at every load. Never recalculate earned XP, coins or HP merely to normalize a save.

## Copy and feature flags

New UI copy should use keyed `t()` / `tItem()` calls at render time. The `translateMessage()` adapter remains for existing English API/validation messages; it is not a reason to introduce another parallel translation dictionary.

`BETA_NOTICE_ENABLED` in `views/beta.mjs` intentionally keeps the support/payment notice off. Its code is retained for a future, explicitly configured rollout; the payment URLs in `support-links.mjs` are test links, not a live billing system.
