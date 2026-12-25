"""Run the whole suite with the portable reader forced.

Native Windows has no descriptor-relative reads, so it always takes this path. Forcing it
on Linux and macOS shows that both readers give the same results for every test:

    python tests/run_portable.py
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import hybrid_engine.source_io as source_io  # noqa: E402

source_io.safe_reads_available = lambda: False

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT / "tests"))
    outcome = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(0 if outcome.wasSuccessful() else 1)
