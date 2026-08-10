"""Allow `python -m android_harness` as a fallback to the console script."""

import sys

from .cli import main

sys.exit(main())
