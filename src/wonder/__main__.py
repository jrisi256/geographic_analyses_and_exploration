"""Lets ``python -m wonder`` work the same as the ``wonder`` command."""

import sys

from wonder.cli import main

sys.exit(main())
