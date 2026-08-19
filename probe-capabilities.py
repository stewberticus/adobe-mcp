#!/usr/bin/env python3
"""
probe-capabilities.py — exercise every Photoshop-MCP command against a scratch
document and classify each as WORKS / PARTIAL / BROKEN, using FUNCTIONAL checks
(not just the return status, which lies for the broken commands).

Run via:  bash test-photoshop.sh --capabilities   (ensures proxy + panel first)
Or directly (proxy must already be up on :3001):  python3 probe-capabilities.py

Writes:  capability-report.json  (machine-readable, diff against PHOTOSHOP-MCP-CAPABILITIES.md)
Prints:  a human-readable summary table.

Design note: classify by FUNCTIONAL checks, not return status. Cutout commands
(select_subject, remove_background) are verified by measuring the layer's opaque/masked
bounds before/after — no shrink == no-op.

NON-DESTRUCTIVE by rule: we do NOT rasterize unless an op truly requires it. place_image
yields a SMART OBJECT (and returns its new layerId), and Sensei select/mask run on the smart
object directly — so the probe keeps layers as smart objects and exercises rasterize_layer only
as its own isolated capability test (verifying the SMARTOBJECT->PIXEL flip).

ENV CAVEAT (2026-07-10): cutouts verified working on HOME wifi; they appeared to no-op on
CORPORATE wifi last time (possibly Adobe Sensei cloud reachability under corporate security) —
unresolved. Re-run per network and set PS_VARIANT; a cutout "BROKEN" here may be environment-specific.
"""
import json, os, subprocess, threading, time

HOME = os.path.expanduser("~")
REPO = f"{HOME}/mcp-servers/adobe-mcp"
BIN = f"{REPO}/.venv/bin/adobe-photoshop"
TEST_IMG = f"{HOME}/ClaudeWorkspace/surreal-waterfall/references/final/character.jpg"  # subject on contrasting bg
REPORT = f"{REPO}/capability-report.json"

env = {"PATH": "/usr/bin:/bin", "PROXY_URL": "http://localhost:3001", "APPLICATION": "photoshop"}
# IMPORTANT: drain stderr to a FILE, not an unread PIPE. The MCP server logs to stderr; with
# stderr=PIPE that we never read, the OS pipe buffer (~64KB) fills after ~a dozen commands, the
# server blocks on its next stderr write, and stops responding — a classic unread-pipe deadlock
# that masqueraded as "connection lost / stall after ~13 commands". A file sink has no such limit.
_stderr_sink = open("/tmp/probe-mcp-stderr.log", "w")
proc = subprocess.Popen([BIN], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=_stderr_sink, text=True, bufsize=1, env=env)
_resp = {}
_lock = threading.Lock()
def _reader():
    for line in proc.stdout:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except Exception:
            continue
        if isinstance(m, dict) and "id" in m and m["id"] is not None:
            with _lock:
                _resp[m["id"]] = m
threading.Thread(target=_reader, daemon=True).start()

_id = [100]
def _send(obj):
    proc.stdin.write(json.dumps(obj) + "\n"); proc.stdin.flush()

PACE = 0.2  # seconds between commands — the MCP subprocess connects/disconnects per call; firing
            # them back-to-back races socket.io and hangs after ~a dozen. A small gap avoids it.

def call(tool, args=None, timeout=20):
    """Call a tool; return (ok, payload_dict_or_None, raw_text).
    Default 20s; AI/isolation calls override higher. On a no-response timeout we RETRY ONCE (a
    transient transport hiccup self-heals); only a SECOND consecutive timeout is a real stall ->
    fail-fast via _abort_stall. Retry is safe here: a hung call got no response, so it almost never
    executed; and this is a disposable scratch doc."""
    time.sleep(PACE)
    m = None
    for attempt in (1, 2):
        i = _id[0]; _id[0] += 1
        _send({"jsonrpc": "2.0", "id": i, "method": "tools/call",
               "params": {"name": tool, "arguments": args or {}}})
        t0 = time.time()
        while time.time() - t0 < timeout:
            with _lock:
                if i in _resp:
                    m = _resp.pop(i); break
            time.sleep(0.08)
        if m is not None:
            break
        if attempt == 1:
            time.sleep(0.6)          # transport hiccup — brief pause, then one retry
            continue
        _abort_stall(tool)           # second consecutive timeout == real stall; fail-fast (exits)
        return (False, None, "TIMEOUT")  # unreachable
    if "error" in m:
        return (False, None, json.dumps(m["error"])[:300])
    res = m.get("result", {}) or {}
    content = res.get("content") or []
    text = (content[0].get("text") if content and isinstance(content[0], dict) else "") or ""
    is_err = bool(res.get("isError")) or text.lower().startswith("error")
    payload = None
    try:
        payload = json.loads(text)
    except Exception:
        pass
    ok = (not is_err) and (payload is None or payload.get("status") == "SUCCESS")
    return (ok, payload, text[:300])

def area(b):
    if not b:
        return 0
    return max(0, (b.get("right", 0) - b.get("left", 0))) * max(0, (b.get("bottom", 0) - b.get("top", 0)))

def bounds(layer_id):
    ok, p, _ = call("get_layer_bounds", {"layer_id": layer_id})
    return p.get("response") if (ok and p) else None

def top_layer_id():
    ok, p, _ = call("get_layers")
    if ok and p:
        lyrs = p.get("response") or p.get("layers") or []
        if lyrs:
            return lyrs[0].get("id")
    return None

def placed_layer_id(p):
    """place_image now returns the new smart-object id in response.layerId."""
    if p and isinstance(p.get("response"), dict):
        return p["response"].get("layerId")
    return None

def layer_type(layer_id):
    ok, p, _ = call("get_layers")
    for L in ((p.get("response") or p.get("layers") or []) if (ok and p) else []):
        if L.get("id") == layer_id:
            return L.get("type")
    return None

def layer_count():
    ok, p, _ = call("get_layers")
    if ok and p:
        return len(p.get("response") or p.get("layers") or [])
    return -1

def place_and_fit(target_id, canvas_w, canvas_h):
    """Place TEST_IMG onto target_id, then scale it to FILL the canvas. place_image honors the
    image's embedded DPI (not fit-to-canvas), so a high-DPI source lands tiny on a low-DPI doc —
    cutout tests need a canvas-filling subject or Sensei has nothing meaningful to isolate.
    Returns (layer_id, filled_area)."""
    import math
    _, p, _ = call("place_image", {"layer_id": target_id, "image_path": TEST_IMG})
    lid = placed_layer_id(p) or top_layer_id()
    b = bounds(lid); w = (b["right"] - b["left"]) if b else 0; h = (b["bottom"] - b["top"]) if b else 0
    if w > 0 and h > 0 and (w < canvas_w * 0.9 or h < canvas_h * 0.9):
        pct = int(math.ceil(max(canvas_w / w, canvas_h / h) * 100))
        call("scale_layer", {"layer_id": lid, "width": pct, "height": pct, "anchor_position": "MIDDLECENTER"})
    return lid, area(bounds(lid))

def _abort_stall(tool):
    """Fail-fast on the FIRST timeout. A stall (open modal / lost panel connection / zombie MCP
    server) makes every downstream verdict false — the old probe silently cascaded to BROKEN here,
    which is exactly how the original 'cutouts broken' misdiagnosis was manufactured. Abort loudly
    instead, write a partial report, and stop."""
    print(f"\n!! STALLED on '{tool}' — no response within timeout. NOT a capability result.")
    print("   Likely: open modal dialog in PS, lost panel connection, or a leftover/zombie MCP server.")
    print("   Remaining commands intentionally NOT run (a stall falsifies every downstream verdict).")
    print("   Fix (reconnect panel / dismiss dialog / kill stray adobe-* servers), then re-run.")
    try:
        results.append({"command": tool, "status": "STALL-ABORT", "detail": "aborted here (modal/connection/zombie)"})
        with open(REPORT, "w") as f:
            json.dump({"photoshop_variant": os.environ.get("PS_VARIANT", "unknown"),
                       "aborted": True, "aborted_on": tool, "results": results}, f, indent=2)
        print(f"== wrote PARTIAL {REPORT} (aborted at {tool}) ==")
    except Exception as e:
        print(f"   (could not write partial report: {e})")
    try:
        proc.terminate()
    except Exception:
        pass
    import sys as _sys
    _sys.stdout.flush()  # os._exit skips buffer flush — flush so the printed table isn't lost
    os._exit(2)

results = []
def rec(command, status, detail=""):
    results.append({"command": command, "status": status, "detail": detail})
    print(f"  {status:8} {command:34} {detail}")

# --- handshake ---
_send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
       "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                  "clientInfo": {"name": "probe", "version": "1"}}})
time.sleep(0.5)
_send({"jsonrpc": "2.0", "method": "notifications/initialized"})
time.sleep(0.5)

print("== Photoshop MCP capability probe ==")
okc = call("get_documents")[0]
rec("get_documents", "WORKS" if okc else "BROKEN", "read handshake")

# --- create_document (expect PARTIAL: errors but creates) ---
ok, p, raw = call("create_document", {"document_name": "probe-doc", "width": 900, "height": 600,
                                      "resolution": 72, "color_mode": "RGB"})
ok_info, info, _ = call("get_document_info")
made = bool(ok_info and info and info.get("response", {}).get("width") == 900)
rec("create_document", "WORKS" if ok and made else ("PARTIAL" if made else "BROKEN"),
    "doc created at requested size" + ("" if ok else " but call errored (fill/name skipped)"))

# --- base fill ---
ok1 = call("select_rectangle", {"layer_id": 1, "bounds": {"left": 0, "top": 0, "right": 900, "bottom": 600},
                                "feather": 0, "anti_alias": False})[0]
ok2 = call("fill_selection", {"layer_id": 1, "color": {"red": 61, "green": 109, "blue": 114}})[0]
rec("select_rectangle", "WORKS" if ok1 else "BROKEN")
rec("fill_selection", "WORKS" if ok2 else "BROKEN")

# --- create_pixel_layer ---
ok, p, _ = call("create_pixel_layer", {"layer_name": "probe-img", "fill_neutral": False})
plid = None
if ok and p:
    plid = (p.get("layers") or [{}])[0].get("id")
rec("create_pixel_layer", "WORKS" if ok else "BROKEN", f"id={plid}")

# --- place_image (expect WORKS: returns new smart-object layerId, NON-DESTRUCTIVE) ---
placed_id = None
if plid and os.path.exists(TEST_IMG):
    ok, p, raw = call("place_image", {"layer_id": plid, "image_path": TEST_IMG})
    placed_id = placed_layer_id(p) or top_layer_id()
    nb = bounds(placed_id)
    ptype = layer_type(placed_id)
    placed = placed_id is not None and area(nb) > 0
    rec("place_image", "WORKS" if ok and placed else ("PARTIAL" if placed else "BROKEN"),
        f"returns id={placed_id}, type={ptype}, area={area(nb)}" + ("" if ok else " (call errored)"))
else:
    rec("place_image", "SKIPPED", "no test image or no pixel layer")

# --- SCALE-TO-FIT workflow (the real challenge: place native-size, then fit-to-canvas) ---
if plid and os.path.exists(TEST_IMG):
    import math
    call("create_pixel_layer", {"layer_name": "fit-test", "fill_neutral": False})
    _, fp, _ = call("place_image", {"layer_id": top_layer_id(), "image_path": TEST_IMG})
    ft = placed_layer_id(fp) or top_layer_id()  # scale a SMART OBJECT — non-destructive, no rasterize
    nb = bounds(ft)
    CW, CH = 900, 600  # scratch canvas
    nw = (nb["right"] - nb["left"]) if nb else 0
    nh = (nb["bottom"] - nb["top"]) if nb else 0
    if nw > 0 and nh > 0:
        scale_pct = int(math.ceil(max(CW / nw, CH / nh) * 100))
        call("scale_layer", {"layer_id": ft, "width": scale_pct, "height": scale_pct, "anchor_position": "MIDDLECENTER"})
        fb = bounds(ft)
        fw = (fb["right"] - fb["left"]) if fb else 0
        fh = (fb["bottom"] - fb["top"]) if fb else 0
        fills = fw >= CW * 0.98 and fh >= CH * 0.98
        rec("scale_to_fit (workflow)", "WORKS" if fills else "CHECK",
            f"native {nw}x{nh} -> {scale_pct}% -> {fw}x{fh} vs {CW}x{CH} " +
            ("(fills canvas ✓)" if fills else "(does NOT fill — source too small or scale quirk)"))
    else:
        rec("scale_to_fit (workflow)", "BROKEN", "could not read native bounds after place")

# --- rename (on the smart object; non-destructive) ---
if placed_id:
    ok = call("rename_layer", {"layer_id": placed_id, "new_layer_name": "SUBJECT"})[0]
    rec("rename_layer", "WORKS" if ok else "BROKEN")

# --- rasterize_layer: tested as its OWN capability on a DEDICATED smart object, NOT forced on
#     working layers (rule: rasterize only when necessary). Functional check: SMARTOBJECT -> PIXEL. ---
if plid and os.path.exists(TEST_IMG):
    call("create_pixel_layer", {"layer_name": "raster-test", "fill_neutral": False})
    _, rtp, _ = call("place_image", {"layer_id": top_layer_id(), "image_path": TEST_IMG})
    rtid = placed_layer_id(rtp) or top_layer_id()
    t_before = layer_type(rtid)
    ok = call("rasterize_layer", {"layer_id": rtid})[0]
    t_after = layer_type(rtid)
    rec("rasterize_layer",
        "WORKS" if ok and t_before == "SMARTOBJECT" and t_after == "PIXEL" else ("PARTIAL" if ok else "BROKEN"),
        f"type {t_before} -> {t_after}" + (" (flattens smart object on demand ✓)" if t_after == "PIXEL" else ""))

# --- transforms on the SMART OBJECT (non-destructive; functional: bounds change) ---
if placed_id:
    b0 = bounds(placed_id)
    ok = call("scale_layer", {"layer_id": placed_id, "width": 60, "height": 60, "anchor_position": "MIDDLECENTER"})[0]
    b1 = bounds(placed_id)
    rec("scale_layer", "WORKS" if ok and area(b1) and area(b1) != area(b0) else ("PARTIAL" if ok else "BROKEN"),
        "MIDDLECENTER (no underscore); bounds changed" if area(b1) != area(b0) else "no bounds change")
    ok = call("flip_layer", {"layer_id": placed_id, "axis": "vertical"})[0]
    rec("flip_layer", "WORKS" if ok else "BROKEN")
    b2 = bounds(placed_id)
    ok = call("translate_layer", {"layer_id": placed_id, "x_offset": 40, "y_offset": -40})[0]
    b3 = bounds(placed_id)
    rec("translate_layer", "WORKS" if ok and b3 != b2 else ("PARTIAL" if ok else "BROKEN"),
        "y_offset<0 = down")

# --- ISOLATION: remove_background on a SMART OBJECT scaled-to-fill, NO rasterize (bounds shrink) ---
if plid and os.path.exists(TEST_IMG):
    call("create_pixel_layer", {"layer_name": "rb-test", "fill_neutral": False})
    rb, fitted = place_and_fit(top_layer_id(), 900, 600)
    if fitted < 900 * 600 * 0.25:
        rec("remove_background", "INCONCLUSIVE", f"placement too small to test ({fitted}px) — setup, not the command")
    else:
        before = area(bounds(rb))
        ok, p, raw = call("remove_background", {"layer_id": rb}, timeout=45)
        after = area(bounds(rb))
        shrank = before > 0 and after > 0 and after < before * 0.92
        rec("remove_background", "WORKS" if shrank else "BROKEN",
            f"opaque area {before}->{after} " + ("(isolated ✓, on smart object)" if shrank
             else "(NO-OP — check network/Sensei reachability, esp. on corporate wifi)"))

# --- ISOLATION: select_subject + mask (functional: masked bounds must shrink) ---
if plid and os.path.exists(TEST_IMG):
    call("create_pixel_layer", {"layer_name": "ss-test", "fill_neutral": False})
    ss, fitted = place_and_fit(top_layer_id(), 900, 600)
    if fitted < 900 * 600 * 0.25:
        rec("select_subject", "INCONCLUSIVE", f"placement too small to test ({fitted}px) — setup, not the command")
    else:
        before = area(bounds(ss))
        ok_s, _, _ = call("select_subject", {"layer_id": ss}, timeout=45)
        ok_m, _, _ = call("add_layer_mask_from_selection", {"layer_id": ss})
        after = area(bounds(ss))
        shrank = before > 0 and after > 0 and after < before * 0.92
        rec("select_subject", "WORKS" if shrank else "BROKEN",
            f"masked area {before}->{after} " + ("(isolated ✓, on smart object)" if shrank
             else "(NO-OP — check network/Sensei reachability, esp. on corporate wifi)"))
    # NOTE: add_layer_mask_from_selection is tested INDEPENDENTLY below with a rectangle
    # selection — do NOT judge it here, where it inherits select_subject's degenerate selection.

# --- MASK + SCALE question: does a real rect mask survive scaling? ---
if plid:
    call("create_pixel_layer", {"layer_name": "mask-scale-test", "fill_neutral": False})
    ms = top_layer_id()
    call("select_rectangle", {"layer_id": ms, "bounds": {"left": 0, "top": 0, "right": 900, "bottom": 600}})
    call("fill_selection", {"layer_id": ms, "color": {"red": 200, "green": 120, "blue": 40}})
    # mask to a centered rectangle (INDEPENDENT test of add_layer_mask_from_selection)
    call("select_rectangle", {"layer_id": ms, "bounds": {"left": 350, "top": 200, "right": 550, "bottom": 400}})
    ok_mask = call("add_layer_mask_from_selection", {"layer_id": ms})[0]
    a_before = area(bounds(ms))
    _full = 900 * 600
    rec("add_layer_mask_from_selection",
        "WORKS" if ok_mask and 0 < a_before < _full * 0.9 else ("CHECK" if ok_mask else "BROKEN"),
        f"rect mask → visible area {a_before} of {_full}")
    call("scale_layer", {"layer_id": ms, "width": 50, "height": 50, "anchor_position": "MIDDLECENTER"})
    a_after = area(bounds(ms))
    # if mask scales with layer, visible area should roughly quarter (50% x 50%)
    ratio = (a_after / a_before) if a_before else 0
    followed = 0.15 < ratio < 0.45
    rec("mask_follows_scale?", "WORKS" if followed else "CHECK",
        f"visible-area ratio after 50% scale = {ratio:.2f} " +
        ("(mask scaled with layer, as expected)" if followed else "(unexpected — inspect)"))

# --- clear_selection (expect BROKEN) ---
call("select_rectangle", {"layer_id": 1, "bounds": {"left": 0, "top": 0, "right": 100, "bottom": 100}})
ok = call("clear_selection")[0]
rec("clear_selection", "WORKS" if ok else "BROKEN", "" if ok else "layerId undefined error")

# --- adjustment layers (functional: layer count increases) ---
for tool, args in [
    ("add_color_balance_adjustment_layer", {"layer_id": 1}),
    ("add_vibrance_adjustment_layer", {"layer_id": 1, "vibrance": 20}),
    ("add_black_and_white_adjustment_layer", {"layer_id": 1}),
    ("add_brightness_contrast_adjustment_layer", {"layer_id": 1, "brightness": 10}),
]:
    c0 = layer_count(); ok = call(tool, args)[0]; c1 = layer_count()
    if c0 == -1 or c1 == -1:
        rec(tool, "INCONCLUSIVE", "get_layers verification unavailable (modal dialog open in PS, or connection lost) — re-run")
    else:
        rec(tool, "WORKS" if ok and c1 > c0 else ("PARTIAL" if ok else "BROKEN"), f"layers {c0}->{c1}")

# --- layer styles (ok/error) ---
tgt = placed_id or 1
for tool, args in [
    ("add_stroke_layer_style", {"layer_id": tgt, "size": 4}),
    ("add_drop_shadow_layer_style", {"layer_id": tgt}),
    ("create_gradient_layer_style", {"layer_id": tgt, "angle": 90, "type": "LINEAR",
        "color_stops": [{"location": 0, "color": {"red": 0, "green": 0, "blue": 0}},
                        {"location": 100, "color": {"red": 255, "green": 255, "blue": 255}}],
        "opacity_stops": [{"location": 0, "opacity": 100}, {"location": 100, "opacity": 100}]}),
]:
    ok = call(tool, args)[0]
    rec(tool, "WORKS" if ok else "BROKEN")

# --- blurs ---
for tool, args in [("apply_gaussian_blur", {"layer_id": tgt, "radius": 4}),
                   ("apply_motion_blur", {"layer_id": tgt, "angle": 0, "distance": 20})]:
    ok = call(tool, args)[0]
    rec(tool, "WORKS" if ok else "BROKEN")

# --- misc selections / ops (ok/error) ---
for tool, args in [
    ("select_ellipse", {"layer_id": 1, "bounds": {"left": 100, "top": 100, "right": 400, "bottom": 400}}),
    ("select_polygon", {"layer_id": 1}),
    ("select_sky", {"layer_id": 1}),
    ("invert_selection", {}),
    ("set_layer_visibility", {"layer_id": tgt, "visible": True}),
    ("duplicate_layer", {"layer_to_duplicate_id": 1, "duplicate_layer_name": "dup"}),
    ("move_layer", {"layer_id": 1, "position": "UP"}),
    ("set_layer_properties", {"layer_id": tgt, "layer_opacity": 90}),
]:
    ok = call(tool, args)[0]
    rec(tool, "WORKS" if ok else "BROKEN")

# --- group ---
c0 = layer_count(); ok = call("group_layers", {"group_name": "G", "layer_ids": [str(1)]})[0]
rec("group_layers", "WORKS" if ok else "BROKEN")

# --- export / save (functional: file exists) ---
outpng = "/tmp/probe_layer.png"
try:
    os.remove(outpng)
except OSError:
    pass
if placed_id:
    ok = call("export_layers_as_png", {"layers_info": [{"layerId": placed_id, "filePath": outpng}]})[0]
    rec("export_layers_as_png", "WORKS" if ok and os.path.exists(outpng) else ("PARTIAL" if ok else "BROKEN"),
        "file written" if os.path.exists(outpng) else "no file")
outpsd = "/tmp/probe_doc.psd"
try:
    os.remove(outpsd)
except OSError:
    pass
ok = call("save_document_as", {"file_path": outpsd, "file_type": "PSD"})[0]
rec("save_document_as", "WORKS" if ok and os.path.exists(outpsd) else ("PARTIAL" if ok else "BROKEN"),
    "file written" if os.path.exists(outpsd) else "no file")

# --- summary + report ---
summary = {}
for r in results:
    summary.setdefault(r["status"], 0)
    summary[r["status"]] += 1
report = {"photoshop_variant": os.environ.get("PS_VARIANT", "unknown — set PS_VARIANT env when running"),
          "results": results, "summary": summary}
with open(REPORT, "w") as f:
    json.dump(report, f, indent=2)
print("\n== summary ==", summary)
print(f"== wrote {REPORT} ==")
print("Next: diff this against PHOTOSHOP-MCP-CAPABILITIES.md §2-§4 and update any changed rows + the Last-verified date.")
proc.terminate()
