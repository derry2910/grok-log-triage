"""Allow `python -m grok_log_triage`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())