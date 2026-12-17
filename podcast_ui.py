#!/usr/bin/env python3
"""Luna Studio launcher (formerly the single-file Luna Podcast Video Studio).

    python3 podcast_ui.py [--dir 工作根目錄] [--port 8080] [--host 127.0.0.1] [--open]

The previous single-file version is preserved in git history (commit cc59b63).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from luna_studio.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
