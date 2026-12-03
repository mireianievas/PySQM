"""Entry point for ``python -m pysqm``."""

import sys

from pysqm.app import Application

if __name__ == "__main__":
    sys.exit(Application().run())
