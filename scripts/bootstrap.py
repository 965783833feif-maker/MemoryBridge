#!/usr/bin/env python3
"""Initialize an empty, local MemoryBridge store."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

if __name__ == "__main__":
    try:
        from bridge import ROOT, initialize
        print(initialize(), ROOT)
    except (ValueError, OSError) as error:
        sys.exit(str(error))
