"""Before ClaudeVM goes, project folders get back the permissions they had. Real folders and real permissions in a throw-away place."""
import unittest
from unittest.mock import patch

from test_autonomy import Work, enclosed, f, offline, places
import leave


def rights(path):
    # Windows marks a list it has written itself with AI. The entries are what counts.
    return enclosed.rights(path).replace("D:AI(", "D:(")


class Leaving(Work):
    def test_every_folder_is_as_before(self):
        (self.p/"a.txt").write_text("1")
        (self.p/".env").write_text("K=1")
        far = self.folder("合同")
        places.add(str(far))
        before = [rights(p) for p in (self.p, self.p/"a.txt", self.p/".env", far)]
        offline.prepare(self.p, "项目", "", False)
        offline.prepare(far, "合同", "", True)
        self.assertEqual(2, len(offline._book()))
        self.assertNotEqual(before[0], rights(self.p))
        self.assertEqual(0, leave.main())
        self.assertEqual({}, offline._book())
        self.assertEqual(before, [rights(p) for p in (self.p, self.p/"a.txt", self.p/".env", far)])
        self.assertEqual("1", (self.p/"a.txt").read_text())

    def test_one_that_is_gone_or_in_use_does_not_stop_the_others(self):
        offline.prepare(self.p, "项目", "", False)
        gone = self.folder("旧")
        places.add(str(gone))
        offline.prepare(gone, "旧", "", True)
        gone.rmdir()
        far = self.folder("合同")
        places.add(str(far))
        offline.prepare(far, "合同", "", True)
        real = enclosed.close
        with patch.object(enclosed, "close", lambda path, sid: path != self.p and real(path, sid)):
            self.assertEqual(1, leave.main())
        self.assertEqual(["项目"], list(offline._book()))
        self.assertEqual(0, leave.main())


for _name in [n for n in dir(Work) if n.startswith("test_")]:
    setattr(Leaving, _name, None)


if __name__ == "__main__":
    unittest.main()
