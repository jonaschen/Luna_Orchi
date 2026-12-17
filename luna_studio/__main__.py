"""`python3 -m luna_studio` — web UI by default, plus CLI subcommands (see luna_studio/cli.py)."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
