# Photoshop MCP — Capabilities & Workarounds

> **Purpose:** The authoritative, evidence-based guide to what the adobe-mcp **Photoshop**
> tools can and cannot do in their current state. Read this BEFORE planning any Photoshop-MCP
> task so you can tell the user up front what is achievable and what will fail.
>
> **This document is self-correcting** — see [§7 Update Route](#7-update-route). Do not trust
> it blindly if the "Last verified" data is stale; re-run the probe.

---

## 0. Verification status

| Field | Value |
|---|---|
| **Last verified** | **2026-07-10** (full clean probe run) |
| **Network when verified** | ⚠️ **HOME wifi** (Pliening). Last time was CORPORATE wifi. See the env caveat below — cutout results may be network-dependent. |
| **Photoshop variant tested** | **Regular Photoshop 2026 = v27.8.0** (from app Info.plist) — meets the 26.0+ requirement; version is NOT the cause. (Beta here is v25.9.0 — *below* 26.0, so Beta is worse.) |
| **How verified** | Full automated probe (`probe-capabilities.py`) completed cleanly with functional checks: **31 WORKS / 3 PARTIAL / 3 BROKEN**. Cutouts also verified manually (clean subject cutout, visual). |
| **Plugin** | `adb-mcp` UXP panel + Node proxy `:3001` + Python MCP server |

> ✅ **MAJOR UPDATE (2026-07-10) — the old "cutouts broken / photobash not viable" verdict was a
> MISDIAGNOSIS (on home wifi).** `select_subject` and `remove_background` **WORK** on PS 27.8:
> both shrank a scaled-to-fill subject `549340 → 254881` px (~46%), on a non-destructive **smart
> object**, no rasterization. The original false negative had three compounding causes, all now
> understood/fixed:
> 1. **`place_image` bug** (stale layer id after the placeEvent replace) → the old probe fed cutout
>    tests an empty/degenerate layer. FIXED (place_image now returns the new smart-object id).
> 2. **DPI placement quirk** — `place_image` places at the image's *physical* size (honors embedded
>    DPI), so a 999-DPI source on a 72-DPI doc lands ~14× tiny. Cutout tests now scale-to-fill first.
> 3. **Probe transport deadlock** — the probe read stdout but not stderr; the MCP server's stderr
>    pipe filled (~64KB, ~13 commands) and it hung, cascading false BROKENs. FIXED (drain stderr).
>
> ⚠️ **ENVIRONMENT CAVEAT — do NOT assume this holds on corporate wifi.** All 2026-07-10 results are
> from HOME wifi. Last time (employer's corporate network, undocumented security) the cutouts
> appeared to no-op. It is UNRESOLVED whether that was the `place_image`/probe confounds above
> (network-independent) or genuine corporate interference with **Adobe Sensei** cloud endpoints
> (Select Subject / Remove Background can phone home; corporate TLS-inspection/forward-proxy could
> break that while localhost:3001 keeps working). The localhost proxy port is NOT firewall-blocked.
> **Re-test cutouts on corporate wifi before trusting them there** (planned Mon 2026-07-13; toggle
> Select Subject Device-vs-Cloud as part of the test). Keep verdicts tagged by network.
>
> **Requirement:** Photoshop 26.0+ with Developer Mode (Settings → Plugins). Only *Premiere* needs
> Beta. Documented upstream limits: proof-of-concept; text sizing/positioning unreliable; font list
> capped at 1000.

---

## 1. HEADLINE: is a photobash viable right now?

**Yes, on home wifi (verified 2026-07-10) — with a corporate-wifi asterisk (§0 caveat).** Subject
isolation works: **`select_subject`** and **`remove_background`** both cleanly isolate the subject
on PS 27.8 (probe + manual verified, ~46% bounds shrink on a non-destructive smart object). So a
real photobash — place → scale-to-fill → cut out → mask → grade → composite — is achievable now.

**The non-destructive workflow (preferred):** `place_image` yields a **smart object** (it does NOT
auto-rasterize, and returns the new layer id). Sensei select/mask work directly on the smart object,
so scaling stays high-quality and edits stay reversible. Only call `rasterize_layer` when a
raster-only op genuinely needs it.

**Also fully working** (probe 2026-07-10): rectangular/elliptical/polygon + feathered masks,
`select_sky`, `invert_selection`, scaling/flip/move, fills, all 4 adjustment layers, stroke &
drop-shadow styles, gaussian & motion blur, duplicate/visibility/properties, and
`export_layers_as_png` + `save_document_as` (files written). Masks scale with their layer (verified).

**⚠️ Before promising a photobash on the CORPORATE network, re-verify** — see §0 env caveat; the
Sensei cutouts may or may not survive corporate security. On home wifi, go ahead.

**Still limited/broken (§3):** `create_gradient_layer_style`, `group_layers`, `clear_selection`
(never call); `create_document`/`scale_layer` PARTIAL. New plugin bugs: `set_active_document`
(type error), `place_image` DPI/no-fit (you must scale-to-fill after placing).

---

## 2. Confirmed WORKING (regular Photoshop)

| Command | Notes |
|---|---|
| `get_documents`, `get_document_info`, `get_layers`, `get_layer_bounds`, `get_document_image` | All reads reliable. Use these to VERIFY results — never trust a write's return value alone. |
| `select_rectangle` | Works; supports `feather` + `anti_alias`. |
| `fill_selection` | Works. Use to establish a base color / fill regions. |
| `create_pixel_layer` | Works; returns the new layer id. |
| `rename_layer` | Works. |
| `rasterize_layer` | Works (turns a placed smart object into pixels). |
| `scale_layer` | Works — **but `anchor_position` uses NO underscore**: `MIDDLECENTER`, `TOPLEFT`, `BOTTOMRIGHT`, etc. `MIDDLE_CENTER` throws. |
| `flip_layer` | Works (`axis: "vertical"` etc.). |
| `translate_layer` | Works. **Counter-intuitive:** `y_offset` NEGATIVE = move DOWN, positive = up; `x_offset` negative = left. |
| `add_layer_mask_from_selection` | Works — but the result is only as good as the SELECTION. With a rectangle it gives a rectangular/feathered mask (crude, see §5). |

---

## 3. Confirmed BROKEN / PARTIAL (regular Photoshop)

| Command | Status | Behavior & workaround |
|---|---|---|
| `create_document` | ⚠️ PARTIAL | Throws `Cannot set properties of null (setting 'allLocked')`, but **DOES create a correct-size doc** — fill_color and name NOT applied. **Workaround:** call it, ignore the error, `get_document_info` to adopt the new active doc, then fill the background yourself. |
| `scale_layer` | ⚠️ PARTIAL | Reported "no bounds change" on a tiny (114×76) subject in the probe — likely a rounding/tiny-input artifact rather than a true failure; scale-to-fit at larger sizes works (§5). Verify on a full-size layer before relying on it. Note `anchor_position` uses NO underscore (`MIDDLECENTER`). |
| `translate_layer` | ⚠️ PARTIAL | Works; `y_offset` NEGATIVE = DOWN (counter-intuitive). PARTIAL flag was the probe's strict bounds-delta check. |
| `create_gradient_layer_style` | ❌ BROKEN | Probe 2026-07-10: call errored. Stroke & drop-shadow styles work; gradient does not. Investigate descriptor. |
| `group_layers` | ❌ BROKEN | Probe 2026-07-10: call errored. No in-MCP workaround yet. |
| `clear_selection` | ❌ BROKEN | `selectRectangle : Could not find layerId : undefined`. **Never call it.** Selections are replaced by the next `select_*` and clear on their own. |
| `set_active_document` | ❌ BROKEN (new, 2026-07-10) | Throws `... is of type object. Expecting type Document.` — passes the doc *descriptor* where a Document instance is required. Can't switch active doc via MCP; work on whatever doc is already active. |
| ~~`select_subject`~~ ~~`remove_background`~~ | ✅ **now WORKS** | Moved to §2 — both isolate the subject on PS 27.8 (home wifi). See §0 for the misdiagnosis story + corporate-wifi caveat. |
| ~~`place_image`~~ | ✅ **now FIXED** | Moved to §2 — returns the new smart-object id, no error, non-destructive. But it places at DPI/physical size (NOT fit-to-canvas) → scale-to-fill after (§5). |

---

## 4. NOW TESTED (clean probe 2026-07-10) — previously "untested" tail

The stderr-deadlock fix let the probe complete this whole tail. **All of the following are WORKS**
(functional checks: adjustment/style/blur = layer-count or ok; export/save = file written):

- **Adjustment layers:** `add_color_balance_adjustment_layer`, `add_vibrance_adjustment_layer`,
  `add_black_and_white_adjustment_layer`, `add_brightness_contrast_adjustment_layer` — all WORK.
- **Layer styles:** `add_stroke_layer_style`, `add_drop_shadow_layer_style` WORK;
  `create_gradient_layer_style` **BROKEN** (see §3).
- **Blurs:** `apply_gaussian_blur`, `apply_motion_blur` — WORK.
- **Selections:** `select_ellipse`, `select_polygon`, `select_sky`, `invert_selection` — WORK.
- **Layer ops:** `set_layer_visibility`, `duplicate_layer`, `move_layer`, `set_layer_properties`
  — WORK. `group_layers` **BROKEN** (see §3).
- **Export/save:** `export_layers_as_png` (PNG written), `save_document_as` (PSD written) — WORK.
- **Masks scale with their layer** — verified (visible-area quartered after 50% scale).

**Still genuinely untested** (probe doesn't exercise them): text layers
(`create_single_line_text_layer`, `create_multi_line_text_layer`, `edit_text_layer`),
`align_content`, `crop_document`, clipboard copy/cut/paste, `save_document`,
`generate_image` (Firefly), `remove_layer`, `delete_selection`. Verify ad hoc when needed.

---

## 5. Working with the quirks — practical guidance

**Getting scale right (the #1 gotcha).** `place_image` places at NATIVE pixel size, centered —
it does NOT fit-to-canvas. ✅ **Probe-verified 2026-07-08:** this compute-then-scale workflow
WORKS — a placed image measured 114×76, computing `ceil(max(900/114, 600/76))=790%` and applying
it filled the 900×600 canvas (908×605). Always do this after every `place_image`:
1. `get_layer_bounds(id)` → read current width/height.
2. Compute `scale% = round(target_px / current_px * 100)`.
3. `scale_layer(id, scale%, scale%, "MIDDLECENTER")`.
- To FILL a 1920×1080 canvas the source must be ≥ that size. **Low-res sources can't fill without
  heavy upscaling → blur.** (In the 2026-07-08 attempt the sky was ~800 px and never filled the
  frame — an unsolved issue rooted in source resolution + native placement.) **Pick high-res
  references (≥1920 px on the long edge).**

**Masking quality.** `add_layer_mask_from_selection` is only as good as the selection:
- A `select_rectangle` + heavy `feather` gives a **soft rectangular** mask — it reads as crude/
  vignetted, NOT a clean cutout (observed on the waterfall). Fine for soft atmosphere bands, poor
  for hard-edged subjects.
- Better isolation would come from `select_subject` (BROKEN) or selecting by color/luminosity
  (**UNTESTED — no select-by-color tool is currently exposed; verify**) or hand-drawn
  `select_polygon` (UNTESTED). Until one of those works, expect crude masks.

**Layer masks + scaling — UNVERIFIED (do not assert).** During the 2026-07-08 attempt, a
character layer showed its full image after scaling, and I initially concluded "masks don't scale
with layers." **That conclusion is probably WRONG:** in Photoshop, a layer mask is linked to its
layer by default and scales with it. The likelier cause is that `select_subject` never isolated
anything (whole-layer mask), so scaling merely revealed the un-cut image. **The probe must test
this explicitly** (make a genuine rectangular mask, scale the layer, confirm the mask scales)
before this is stated as a limitation.

**Don't trust return values.** Broken commands return `SUCCESS`. Always verify writes with a read
(`get_layers`, `get_layer_bounds`, `get_document_image`).

**Batch for speed.** Independent/sequential calls can go in one message; the proxy round-trip is
the real speed limit. Don't do one-call-per-message.

---

## 6. Required setup (unchanged)

Photoshop open + `adb-mcp` UXP panel connected + proxy on `:3001`
(`~/mcp-servers/adobe-mcp/start-adobe-proxy.command`). MCP server `adobe-photoshop` enabled in
`/mcp` for the session, and `mcp__adobe-photoshop` allow-listed in settings so no permission
prompts interrupt. See also `~/ClaudeWorkspace/surreal-waterfall/BUILD-RUNBOOK.md`.

---

## 7. Update Route (keep this document honest)

This file must be refreshed whenever the MCP's behavior changes (plugin update, Photoshop update,
switch to Beta). The mechanism:

1. **Run the probe:** `bash ~/mcp-servers/adobe-mcp/test-photoshop.sh --capabilities`
   (proxy + panel must be connected). It exercises every command against a scratch document,
   applies a **functional check** where possible (e.g. bounds shrink after `remove_background`),
   and writes:
   - `~/mcp-servers/adobe-mcp/capability-report.json` (machine-readable)
   - a human-readable summary to stdout.
2. **Diff** the report against §2–§4 of this doc.
3. **For any command whose status changed**, update its row here, and update the
   `Last verified` block (§0) with the new date + Photoshop variant/version.
4. **If an isolation command flips to WORKING** (`select_subject` / `remove_background`),
   **remove or soften the §1 "photobash not viable" verdict** — a real photobash just became
   possible. Conversely, if something regresses, add it to §3.
5. **Update the memory hook** so future sessions read the corrected verdict
   (memory: `photoshop-mcp-capabilities`).

> The probe is the source of truth; this prose is a cache of its last run. When they disagree,
> believe the probe and update the prose.

---

## 8. Prior art & fix leads (researched 2026-07-08 via `gh`)

Upstream: **[`mikechambers/adb-mcp`](https://github.com/mikechambers/adb-mcp)** (654★, 90 forks, actively maintained). Our local repo is the `stewberticus/adobe-mcp` restructure (paths `uxp-plugins/photoshop/commands/` vs upstream `uxp/ps/commands/`).

- **`create_document` `allLocked` error** — KNOWN: upstream issue #7, root cause "no Background layer"; **fixed in the [`bivex/adb-mcp`](https://github.com/bivex/adb-mcp) `codecheck` branch**. Candidate to cherry-pick (also has layer-mask + png-export fixes).
- **`remove_background` / `select_subject` no-op** — **NOT reported upstream** (no matching issue or PR as of 2026-07-08). So our success-but-no-op on PS 27.8 is undocumented — likely version/environment-specific. No off-the-shelf patch.
- **PR #20 "added object selection functionality"** (maxwelljones14, OPEN) — adds **object smart-select via a bounding rectangle** (demonstrated selecting a jacket). A working alternative to the broken `autoCutout`; touches `uxp/ps/commands/selection.js` + `mcp/ps-mcp.py`. **Best lead for getting cutouts working.**
- Our impl to debug/replace: `selectSubject` → `batchPlay({_obj:"autoCutout", sampleAllLayers:false})` (selection.js:58); `removeBackground` → `batchPlay({_obj:"removeBackground"})` (core.js:197). Both run inside the plugin's `execute()` wrapper (check it uses `executeAsModal`).
