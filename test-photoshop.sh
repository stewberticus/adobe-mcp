#!/usr/bin/env bash
#
# test-photoshop.sh — smoke-test the Adobe Photoshop MCP stack end-to-end.
#
# Prereqs (the two things the migration backup could NOT carry):
#   1. Photoshop installed (Creative Cloud). Beta is fine.
#   2. The adb-mcp UXP plugin loaded INSIDE Photoshop (via Adobe UXP Developer
#      Tool → load this repo's plugin, or install the packaged .ccx), with its
#      panel open so it registers with the proxy.
#
# Modes:
#   (default)        smoke test — read-only `get_documents` connectivity check.
#   --capabilities   FULL capability probe — exercises every command against a
#                    scratch doc, classifies WORKS/PARTIAL/BROKEN with functional
#                    checks, writes capability-report.json. Use this to REFRESH
#                    PHOTOSHOP-MCP-CAPABILITIES.md when the MCP/Photoshop changes
#                    (e.g. to detect that a broken feature now works). See §7 of
#                    that doc for the update route.
#
# Prereqs (both modes): Photoshop open + adb-mcp UXP panel connected + proxy.
# A healthy smoke test returns your open documents; "No clients registered for
# application: photoshop" = the UXP panel isn't connected yet.
#
set -euo pipefail
REPO="$HOME/mcp-servers/adobe-mcp"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
MODE="${1:-smoke}"

echo "▶ ensuring a proxy is listening on :3001"
if lsof -nP -iTCP:3001 -sTCP:LISTEN >/dev/null 2>&1; then
  # A proxy (e.g. start-adobe-proxy.command, or your live panel's proxy) is
  # already up. Reuse it — starting a second one would only throw EADDRINUSE.
  STARTED_PROXY=0
  echo "  ✓ proxy already running on :3001 — reusing it (not starting a second one)"
else
  STARTED_PROXY=1
  echo "  starting proxy on :3001"
  ( cd "$REPO/proxy-server" && node . > /tmp/adobe-proxy.log 2>&1 & echo "$!" > /tmp/adobe-proxy.pid )
  sleep 2
  # Only tear down the proxy WE started; never kill a pre-existing one.
  trap 'kill "$(cat /tmp/adobe-proxy.pid 2>/dev/null)" 2>/dev/null || true' EXIT
  cat /tmp/adobe-proxy.log
fi

echo "▶ installed Photoshop version(s) (adb-mcp requires 26.0+):"
find /Applications -maxdepth 3 -iname "Adobe Photoshop*.app" -not -path "*/Contents/*" 2>/dev/null | while read -r app; do
  v=$(defaults read "$app/Contents/Info" CFBundleShortVersionString 2>/dev/null || echo "?")
  major=${v%%.*}; flag=""
  case "$major" in
    ''|*[!0-9]*) flag=" (version unreadable)";;
    *) if [ "$major" -lt 26 ] 2>/dev/null; then flag=" ⚠️ BELOW 26.0 — unsupported by adb-mcp"; fi;;
  esac
  echo "    v$v$flag  ←  $(basename "$app")"
done

if [ "$MODE" = "--capabilities" ] || [ "$MODE" = "capabilities" ]; then
  echo "▶ running FULL capability probe (creates scratch docs in Photoshop)…"
  python3 -u "$REPO/probe-capabilities.py"
else
  echo "▶ calling get_documents through the Photoshop MCP server"
  python3 - <<'PY'
import json, subprocess, time, threading
BIN=f"{__import__('os').path.expanduser('~')}/mcp-servers/adobe-mcp/.venv/bin/adobe-photoshop"
env={"PATH":"/usr/bin:/bin","PROXY_URL":"http://localhost:3001","APPLICATION":"photoshop"}
p=subprocess.Popen([BIN],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                   stderr=subprocess.PIPE,text=True,bufsize=1,env=env)
out=[]; threading.Thread(target=lambda:[out.append(l.strip()) for l in p.stdout],daemon=True).start()
for r in [
 {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1"}}},
 {"jsonrpc":"2.0","method":"notifications/initialized"},
 {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_documents","arguments":{}}}]:
    p.stdin.write(json.dumps(r)+"\n"); p.stdin.flush(); time.sleep(0.5)
time.sleep(12); p.terminate()
for l in out:
    try: m=json.loads(l)
    except: continue
    if m.get("id")==2:
        print("TOOL RESULT:", json.dumps(m, indent=2)[:800])
PY
fi

if [ "${STARTED_PROXY:-0}" = 1 ]; then
  echo "▶ proxy log:"; tail -6 /tmp/adobe-proxy.log
else
  echo "▶ (reused an existing proxy; its log is managed by whoever started it)"
fi
