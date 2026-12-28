"""Runs test modules on a Python without lxml and Pillow, by putting empty stand-ins on the path.

Usage: python -B test_native/light.py <module> [module...]
Everything about Office and picture content still needs the real packages. This only covers the rest.
"""
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; sys.path[:0] = [str(ROOT), str(ROOT/"test_native")]
import wire

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        print("stand-ins:", ", ".join(wire.stand_ins(Path(folder))) or "none"); sys.path.append(folder)
        done = unittest.TextTestRunner(sys.stdout, verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:]))
    sys.exit(not done.wasSuccessful())
