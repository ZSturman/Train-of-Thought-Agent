"""Allow ``python -m location_agent``."""

import sys

from location_agent.cli import main

if __name__ == "__main__":
    sys.exit(main())
