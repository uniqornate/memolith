"""Frozen executable entry point for the Memolith backend."""

import os
import sys

# PyInstaller's windowed mode intentionally provides no console streams.
# Some standard-library HTTP logging still expects them to be file-like.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from server import main


if __name__ == "__main__":
    main()
