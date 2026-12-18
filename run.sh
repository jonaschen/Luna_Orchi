#!/usr/bin/env bash
# Luna Studio workstation entry point.
#   ./run.sh [--port N] [--open]   start the web UI (default, same as before)
#   ./run.sh test                  run all unit tests
#   ./run.sh sync [--dry-run]      story DB <-> Google Drive (rclone bisync), then story-bible summary
#   ./run.sh backup                public-repo guard + tests, then push tool code to GitHub
#   ./run.sh <cli command> ...     any `python3 -m luna_studio` command (board, render, daily, bible, guard, ...)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$HERE/.venv/bin/python"
STAMP="$HERE/.venv/.requirements.sha256"

if [ ! -x "$PY" ]; then
  echo "建立 Python 虛擬環境（只需一次）…"
  python3 -m venv "$HERE/.venv"
fi
# Reinstall the optional libraries whenever requirements.txt changes.
if LUNA_HERE="$HERE" "$PY" -c 'import os, sys
h = os.environ["LUNA_HERE"]; sys.path.insert(0, h)
from luna_studio.workstation import requirements_changed
sys.exit(0 if requirements_changed(h + "/requirements.txt", h + "/.venv/.requirements.sha256") else 1)'; then
  echo "安裝／更新 YouTube 套件…"
  "$HERE/.venv/bin/pip" install -q -r "$HERE/requirements.txt"
  LUNA_HERE="$HERE" "$PY" -c 'import os, sys
h = os.environ["LUNA_HERE"]; sys.path.insert(0, h)
from luna_studio.workstation import stamp_requirements
stamp_requirements(h + "/requirements.txt", h + "/.venv/.requirements.sha256")'
fi

command -v ffmpeg >/dev/null 2>&1 || echo "⚠️  找不到 ffmpeg：渲染功能無法使用（sudo apt install ffmpeg）" >&2
# Public-repo guard hooks (never overwrites hooks that are not ours).
if [ -d "$HERE/.git" ]; then
  (cd "$HERE" && "$PY" -m luna_studio guard --install-hooks >/dev/null 2>&1) || true
fi

case "${1:-}" in
  test)
    shift
    cd "$HERE" && exec "$PY" -m unittest discover -s tests "$@" ;;
  sync|backup|guard|board|render|publish|import|scripts|meta|folder|folders|providers|daily|bible|chatgpt-import)
    cd "$HERE" && exec "$PY" -m luna_studio "$@" ;;
esac
exec "$PY" "$HERE/podcast_ui.py" "$@"
