#!/usr/bin/env bash
# Start Luna Studio. First run creates .venv with the optional YouTube libraries.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -x "$HERE/.venv/bin/python" ]; then
  echo "建立 Python 虛擬環境並安裝 YouTube 套件（只需一次）…"
  python3 -m venv "$HERE/.venv"
  "$HERE/.venv/bin/pip" install -q -r "$HERE/requirements.txt"
fi
exec "$HERE/.venv/bin/python" "$HERE/podcast_ui.py" "$@"
