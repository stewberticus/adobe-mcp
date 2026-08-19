# Photoshop MCP — interactive setup guide (detect → guide → re-check, loop until green)

> Built by instantiating the `mcp-smoke-test` skill (`haiggoh/mcp-smoke-test`) for the Adobe
> Photoshop MCP — the method's second worked instance (the first was the Blender MCP). Photoshop's
> bridge is a **3-tier** architecture (Claude → `adobe-photoshop` MCP server → Node proxy on `:3001`
> → in-app UXP panel), so it has one more rung than a single-socket MCP.

Purpose: walk from "nothing connected" to "all green", checking **each prereq in order** and
re-checking after every user action. Each rung is **DETECT** (machine-checkable — the assistant runs
the command) or **GUIDE** (an in-app action the user must take — prompt, wait for confirmation, re-run
the rung's check). Do NOT advance past a red rung; if a later rung fails, drop back to the lowest
failing one.

The single end-to-end green signal for the whole ladder is:
`./test-photoshop.sh` printing a successful `get_documents` response (not "No clients registered").

---

## Rung 1 — adobe-photoshop MCP server ENABLED in Claude  *(DETECT)*

Easy to forget — the server can be disabled per-project via `disabledMcpServers` in `~/.claude.json`.

```sh
python3 - <<'PY'
import json, os
cfg = json.load(open(os.path.expanduser("~/.claude.json")))
proj = os.getcwd()
entry = cfg.get("projects", {}).get(proj, {})
disabled = entry.get("disabledMcpServers", [])
has_user = "adobe-photoshop" in cfg.get("mcpServers", {})
print("DISABLED" if "adobe-photoshop" in disabled else "ENABLED",
      "| user-scope entry exists:", has_user, "| project:", proj)
PY
```

- **Green:** prints `ENABLED` and `user-scope entry exists: True`.
- **If `DISABLED` → GUIDE:** run `/mcp`, select **adobe-photoshop**, enable it for this project; re-run.

## Rung 2 — Photoshop RUNNING  *(DETECT)*

```sh
pgrep -fl "Adobe Photoshop" | head -1 && echo "RUNNING" || echo "NOT RUNNING"
```

- **Green:** a PID + the Photoshop path, then `RUNNING` (requires Photoshop **2026 / ≥ 26.0**).
- **If `NOT RUNNING` → GUIDE:** ask the user to launch Photoshop; wait, then re-run.

## Rung 3 — UXP panel INSTALLED + LOADED  *(DETECT tool / GUIDE load)*

**3a. UXP Developer Tool present (DETECT):**

```sh
test -d "/Applications/Adobe UXP Developer Tool.app" \
  && echo "UXP DT PRESENT" || echo "UXP DT MISSING"
```

- **If MISSING → GUIDE:** install **Adobe UXP Developer Tool** from Creative Cloud Desktop
  (Marketplace → search "UXP Developer Tool" → Install), then continue to 3b.

**3b. Panel loaded (GUIDE — in-app):** In the UXP Developer Tool, **Add** the plugin manifest at
`uxp-plugins/photoshop/manifest.json`, then **Load** it, and open the panel in Photoshop
(Plugins → the adb-mcp panel). Enablement is proven by Rung 5 succeeding. Prompt, wait, proceed.

## Rung 4 — Proxy LISTENING on :3001  *(DETECT)*

The tier-2 Node proxy bridges the MCP server and the panel.

```sh
lsof -nP -iTCP:3001 -sTCP:LISTEN && echo "PROXY LISTENING" || echo "NO PROXY"
```

- **Green:** a `node ... TCP *:3001 (LISTEN)` line then `PROXY LISTENING`.
- **If `NO PROXY` → GUIDE:** start it — double-click `start-adobe-proxy.command` (or run
  `./.venv/bin/adobe-proxy` from the repo). Wait for `listening on 3001`, then re-run this DETECT.

## Rung 5 — Panel CONNECTED (end-to-end)  *(DETECT)*

With Rungs 1–4 green, the panel should be registered with the proxy. The functional check is a
read-only `get_documents` (via `./test-photoshop.sh` smoke, or the MCP tool directly):

- **Green:** `get_documents` returns a document list (or an empty-but-valid response).
- **If it returns `No clients registered` → GUIDE:** the panel is not connected — in the panel,
  click **Connect** (and confirm the proxy on :3001 is up, Rung 4). Drop back to Rung 3b if the panel
  isn't loaded at all. Re-run.

## Rung 6 — (Optional) Select Subject Device vs Cloud  *(GUIDE)*

Only relevant for AI cutouts (`select_subject` / `remove_background`). On a restricted network,
Sensei **Cloud** may be unreachable while **Device** works. Photoshop → Settings → Image Processing
(or the Select Subject flyout) → set **Device** to rule out network interference. See
`PHOTOSHOP-MCP-CAPABILITIES.md` for the per-network caveat.

---

## Final green check *(DETECT — the whole-ladder signal)*

```sh
./test-photoshop.sh
```

Expected: a successful `get_documents` response. If it reports `No clients registered` or a
connection error, return to the lowest failing rung above and loop. For the full functional matrix,
run `./test-photoshop.sh --capabilities` once green.
