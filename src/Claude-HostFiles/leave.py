"""Before ClaudeVM is removed: the rights that closed-in commands were given on project folders are taken back.

The folders stay, some of them outside of the installation. So nothing of ClaudeVM should be left on them. Runs as the ordinary user."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    import offline
    left = 0
    for ref in list(offline._book()):
        try:
            offline.take_back(ref)
        except (OSError, ValueError):
            left += 1  # an entry for a user that does not exist. It opens nothing for anybody
    return left


if __name__ == "__main__":
    print("LEFT", main())
