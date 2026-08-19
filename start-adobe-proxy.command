#!/bin/zsh
# Starts the Adobe MCP command proxy (Photoshop / Premiere / InDesign use it on ws://localhost:3001).
# Illustrator runs its own proxy on 8001 automatically, so it does NOT need this.
# Double-click this file in Finder, or run it in a terminal. Leave it running while you work.
cd "$(dirname "$0")"
echo "Starting Adobe MCP proxy on ws://localhost:3001  (Ctrl-C to stop)"
exec ./.venv/bin/adobe-proxy
