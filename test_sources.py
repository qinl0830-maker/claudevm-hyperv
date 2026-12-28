"""Claude can read all of an ordinary program. Measured with the source of this one, copied into a project with another name.

CVM_SOURCES names another folder to try the same way. What stays closed is tested in test_autonomy.py and test_judgement.py."""
import os, shutil, sys, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from test_collab import Base
import files as f
SOURCE = Path(os.environ.get("CVM_SOURCES") or ROOT/"src")


def words(path):
    """The text of a text file, else None."""
    data = path.read_bytes()
    if not data or b"\0" in data: return None
    try: return data.decode("utf-8-sig")
    except UnicodeDecodeError: return None


class Sources(Base):
    def setUp(self):
        super().setUp(); place = self.projects/"某个程序"
        shutil.copytree(SOURCE, place, ignore=shutil.ignore_patterns("__pycache__"))
        self.texts = {p.relative_to(self.projects).as_posix(): text for p in sorted(place.rglob("*")) if p.is_file() and (text := words(p)) is not None}
        self.assertGreater(len(self.texts), 100)

    def same(self, name, got): return got.lstrip("\ufeff").replace("\r\n", "\n") == self.texts[name].replace("\r\n", "\n")

    def test_one_by_one(self):
        refused, other, began = {}, [], time.monotonic()
        for name in self.texts:
            got, at = "", 0
            try:
                while at is not None: row = self.call("read_file", path=name, **({"offset": at} if at else {})); got += row["text"]; at = row.get("next_offset")
            except (ValueError, OSError) as error: refused[name] = str(error)[:120]; continue
            if not self.same(name, got): other.append((name, row.get("covered")))
        print(f"NOTE readable: {len(self.texts)-len(refused)}/{len(self.texts)}, unchanged: {len(self.texts)-len(refused)-len(other)}, {time.monotonic()-began:.1f} s")
        self.assertEqual({}, refused); self.assertEqual([], other)

    def test_in_a_few_answers(self):
        left, seen, calls, began = list(self.texts), {}, 0, time.monotonic()
        while left:
            row = self.call("read_file", paths=left[:60]); calls += 1
            for one in row["files"]: seen[one["path"]] = one
            after = row.get("next_paths") or []; self.assertLess(len(after), len(left)); left = after+left[60:]
        print(f"NOTE all files in {calls} answers, {time.monotonic()-began:.1f} s")
        self.assertEqual([], [n for n, r in seen.items() if "text" not in r]); self.assertEqual(set(self.texts), set(seen))
        self.assertEqual([], [n for n, r in seen.items() if not r.get("next_offset") and not self.same(n, r["text"])])

    def test_every_file_is_found_by_name(self):
        missing = [n for n in self.texts if n not in [m["path"] for m in self.call("search_files", query=n.rsplit("/", 1)[1], folder="某个程序")["matches"]]]
        self.assertEqual([], missing)


if __name__ == "__main__": unittest.main()
