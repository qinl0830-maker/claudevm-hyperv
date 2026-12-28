"""The shared tools of the workstation, prepared for real from a small package source on this machine.

Every session is a process of its own, as in the product. Runs on the Ubuntu workstation only."""
import base64, concurrent.futures as cf, hashlib, http.server, io, json, os, re, shutil, signal, subprocess, sys, tempfile, threading, time, unittest, unittest.mock, zipfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
SOURCE = next((p for p in (HERE/"toolbox.py", *HERE.glob("src/*/dev/toolbox.py")) if p.is_file()), None)


def wheel(name, version, files, data=None, links=()):
    """A small real wheel with its own list of checksums."""
    out, rows, info = io.BytesIO(), [], f"{name}-{version}.dist-info"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, body in {**files, info+"/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", info+"/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}.items():
            body = body.encode() if isinstance(body, str) else body
            item = zipfile.ZipInfo(path)
            item.external_attr = (0o120777 if path in links else 0o100755 if path.endswith(".sh") else 0o100644) << 16
            z.writestr(item, body)
            rows.append(f"{path},sha256={base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b'=').decode()},{len(body)}")
        z.writestr(info+"/RECORD", "\n".join(rows)+f"\n{info}/RECORD,,\n")
    return out.getvalue()


class Prepared(unittest.TestCase):
    """A home folder of its own and a small package source. No tests in here."""
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="工具 箱 ")))
        self.wheels, self.asked, self.cut, self.slow, self.other = {}, [], {}, 0, {}
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                name = self.path.rsplit("/", 1)[-1]
                begin = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                test.asked.append((name, begin))
                if name in test.other:
                    self.send_response(302); self.send_header("Location", test.other[name]); self.end_headers(); return
                if name not in test.wheels:
                    self.send_error(404); return
                body = test.wheels[name][begin:]
                stop = test.cut.pop(name, None)
                self.send_response(206 if begin else 200); self.send_header("Content-Length", str(len(body))); self.end_headers()
                for i in range(0, len(body) if stop is None else stop, 20000):
                    time.sleep(test.slow)
                    self.wfile.write(body[i:i+20000] if stop is None else body[i:min(i+20000, stop)])
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)
        self.address = f"http://127.0.0.1:{self.server.server_port}/"
        self.packages = {}
        noise = os.urandom(300_000)
        self.add("alpha", "1.0", {"alpha/__init__.py": "import beta\nVALUE='one'\n", "alpha/data.bin": noise})
        self.add("beta", "2.0", {"beta.py": "VALUE='two'\n", "beta-2.0.data/scripts/hello.sh": "#!/bin/sh\necho hello\n"})
        self.add("gamma", "3.0", {"gamma.py": "VALUE='three'\n"})
        self.sets = {"one": ["alpha", "beta"], "two": ["beta", "gamma"]}
        self.write()

    def add(self, name, version, files, wrong=False, **more):
        body = wheel(name, version, files, **more)
        file = f"{name}-{version}-py3-none-any.whl"
        self.wheels[file] = body
        self.packages[name] = dict(version=version, size=len(body), sha256="0"*64 if wrong else hashlib.sha256(body).hexdigest(), license="MIT", url=self.address+file)

    def write(self, where="toolbox.py"):
        """The delivered file with another list and another source, nothing else."""
        text = SOURCE.read_text("utf8")
        begin, end = text.index('LIST = json.loads(r"""'), text.index('""")', text.index('LIST = json.loads(r"""'))+4
        listing = dict(sets={k: dict(title=k, use=k, show=v[:1], packages=v) for k, v in self.sets.items()}, packages=self.packages)
        text = text[:begin]+"LIST = json.loads(r'''"+json.dumps(listing)+"''')"+text[end:]
        self.assertIn('SOURCE = "https://files.pythonhosted.org/"', text)
        text = text.replace('SOURCE = "https://files.pythonhosted.org/"', f"SOURCE = {self.address!r}")
        self.file = self.home/where
        self.file.write_text(text, "utf8")

    def start(self, code, file=None):
        program = f"import sys,json;sys.path.insert(0,{str((file or self.file).parent)!r});import {(file or self.file).stem} as t\ntry: r={code}\nexcept t.Problem as e: r=dict(problem=str(e))\nprint(json.dumps(r))"
        return subprocess.Popen([sys.executable, "-B", "-c", program], stdout=subprocess.PIPE, text=True, env={"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})

    def call(self, code, file=None):
        out, _ = self.start(code, file).communicate(timeout=60)
        return json.loads(out)

    def python(self, code, path=None):
        return subprocess.run([path or str(self.root/"current/bin/python"), "-c", code], capture_output=True, text=True, timeout=30, cwd=self.home)

    @property
    def root(self): return self.home/".local/share/claudevm-tools"

    def count(self, name): return sum(n.startswith(name) for n, _ in self.asked)

    def mine(self, folder):
        try: line = (folder/"cmdline").read_bytes()
        except OSError: return False
        return str(self.file).encode() in line and b"--work" in line

@unittest.skipUnless(sys.platform == "linux" and SOURCE, "runs in the workstation")
class Toolbox(Prepared):
    def test_prepared_once_and_used_by_every_session(self):
        first = self.call("t.prepare(['one'])")
        self.assertEqual("ready", first["state"])
        done = self.python("import alpha;print(alpha.VALUE,alpha.beta.VALUE)", first["python"])
        self.assertEqual("one two\n", done.stdout, done.stderr)
        # another session, later: found without a single request
        before = len(self.asked)
        self.assertEqual(first, self.call("t.prepare(['one'])"))
        told = self.call("t.describe()")
        self.assertIn("Ready now: one.", told); self.assertIn(first["python"], told); self.assertIn("two (two)", told)
        self.assertEqual(before, len(self.asked))
        # the Python of Ubuntu does not see any of it
        self.assertNotEqual(0, subprocess.run(["/usr/bin/python3", "-c", "import alpha"], capture_output=True).returncode)

    def test_many_sessions_download_once(self):
        self.slow = .02
        running = [self.start(f"t.prepare({['one'] if i % 2 else ['two']})") for i in range(8)]
        for item in running:
            self.assertEqual("ready", json.loads(item.communicate(timeout=60)[0])["state"])
        self.assertEqual([1, 1, 1], [self.count(n) for n in ("alpha", "beta", "gamma")])
        self.assertEqual("one three\n", self.python("import alpha,gamma;print(alpha.VALUE,gamma.VALUE)").stdout)

    def test_goes_on_after_an_interruption(self):
        name = next(n for n in self.wheels if n.startswith("alpha"))
        self.cut[name] = 140_000
        self.assertEqual("ready", self.call("t.prepare(['one'])")["state"])
        asked = [b for n, b in self.asked if n == name]
        self.assertEqual(2, len(asked)); self.assertGreater(asked[1], 100_000)

    def test_session_closed_while_preparing(self):
        self.slow = .05
        session = self.start("t.prepare(['one'])")
        while not self.count("alpha"): time.sleep(.05)
        session.kill(); session.communicate()
        for _ in range(200):
            if self.call("t.status()['sets'][0]['state']") == "ready": break
            time.sleep(.1)
        self.assertEqual("ready", self.call("t.prepare(['one'])")["state"])
        self.assertEqual(1, self.count("alpha"))

    def test_worker_killed_in_the_middle(self):
        self.slow = .3
        session = self.start("t.prepare(['one'],wait=1)")
        self.assertEqual("preparing", json.loads(session.communicate(timeout=30)[0])["state"])
        while not any(p.stat().st_size > 20000 for p in self.root.glob("downloads/*.part")): time.sleep(.05)
        found = [int(p.name) for p in Path("/proc").glob("[0-9]*") if self.mine(p)]
        self.assertEqual(1, len(found)); os.kill(found[0], signal.SIGKILL)
        self.slow = 0
        self.assertEqual("ready", self.call("t.prepare(['one'])")["state"])
        self.assertGreater([b for n, b in self.asked if n.startswith("alpha")][1], 0)

    def test_damage_is_found_and_repaired(self):
        self.call("t.prepare(['one','two'])")
        pack = next(self.root.glob("packs/alpha-*"))
        (pack/"alpha/data.bin").unlink()
        states = {r["name"]: r["state"] for r in self.call("t.status()")["sets"]}
        self.assertEqual({"one": "damaged", "two": "ready"}, states)
        self.assertEqual(["one"], self.call("t.repair()"))
        self.assertEqual("one\n", self.python("import alpha;print(alpha.VALUE)").stdout)
        self.assertEqual([2, 1, 1], [self.count(n) for n in ("alpha", "beta", "gamma")])
        # same size, other bytes: only the full check can see that
        file = next(self.root.glob("packs/gamma-*"))/"gamma.py"
        file.write_text(file.read_text().replace("three", "THREE"))
        self.assertEqual(["two"], self.call("t.repair()"))
        self.assertEqual("three\n", self.python("import gamma;print(gamma.VALUE)").stdout)
        # links gone
        shutil.rmtree(self.root/"envs"); self.assertEqual([], self.call("t.repair()"))
        self.assertEqual("three\n", self.python("import gamma;print(gamma.VALUE)").stdout)

    def test_moved_folder_is_put_in_order(self):
        """Another disk, another name of the user: complete, but every link leads to the old place."""
        self.call("t.prepare(['one','two'])"); before = len(self.asked); new = self.home/"另一个 位置"; os.rename(self.root, new)
        (self.home/".config/claudevm").mkdir(parents=True); (self.home/".config/claudevm/tools-folder").write_text(str(new), "utf8")
        self.assertNotEqual(0, self.python("import alpha", str(new/"current/bin/python")).returncode)
        done = self.call("t.prepare(['one'])"); self.assertEqual("ready", done["state"]); self.assertEqual("one\nthree\n", self.python("import alpha,gamma;print(alpha.VALUE);print(gamma.VALUE)", done["python"]).stdout); self.assertEqual(before, len(self.asked))

    def test_wrong_or_dangerous_files_are_never_used(self):
        self.add("wrong", "1", {"wrong.py": ""}, wrong=True)
        self.add("above", "1", {"../../outside.py": ""})
        self.add("rooted", "1", {"/tmp/claudevm-outside.py": ""})
        self.add("linked", "1", {"linked.py": "/etc/passwd"}, links=("linked.py",))
        self.add("moved", "1", {"moved.py": ""}); self.other["moved-1-py3-none-any.whl"] = self.address.replace("127.0.0.1", "localhost")+"beta-2.0-py3-none-any.whl"
        self.add("gone", "1", {"gone.py": ""}); del self.wheels["gone-1-py3-none-any.whl"]
        self.sets.update({n: [n] for n in ("wrong", "above", "rooted", "linked", "moved", "gone")}); self.write()
        for name, word in dict(wrong="校验值不一致", above="不正常", rooted="不正常", linked="不正常", moved="别的网站", gone="404").items():
            with self.subTest(name):
                self.assertIn(word, self.call(f"t.prepare(['{name}'])").get("problem", "nothing"))
                self.assertFalse(list(self.root.glob(f"packs/{name}-*")))
        self.assertFalse((self.root/"outside.py").exists() or Path("/tmp/claudevm-outside.py").exists())
        self.assertEqual("ready", self.call("t.prepare(['two'])")["state"])

    def test_another_version_does_not_disturb_running_work(self):
        old = self.call("t.prepare(['two'])")
        kept = os.path.realpath(self.root/"current")+"/bin/python"
        self.add("gamma", "4.0", {"gamma.py": "VALUE='four'\n"}); self.write()
        new = self.call("t.prepare(['two'])")
        self.assertEqual(old["python"], new["python"])
        self.assertEqual("four\n", self.python("import gamma;print(gamma.VALUE)").stdout)
        self.assertEqual("three\n", self.python("import gamma;print(gamma.VALUE)", kept).stdout)

    def test_remove_keeps_what_others_need(self):
        self.call("t.prepare(['one','two'])")
        self.call("t.remove('one')")
        self.assertEqual({"one": "missing", "two": "ready"}, {r["name"]: r["state"] for r in self.call("t.status()")["sets"]})
        self.assertEqual("two\n", self.python("import beta;print(beta.VALUE)").stdout)
        self.assertNotEqual(0, self.python("import alpha").returncode)

    def test_little_space_and_chosen_place(self):
        text = self.file.read_text("utf8")
        self.file.write_text(text.replace("SPARE = 700_000_000", "SPARE = 10**15"), "utf8")
        self.assertIn("磁盘空间不够", self.call("t.prepare(['two'])")["problem"])
        self.assertEqual([], self.asked)
        self.file.write_text(text, "utf8")
        other = self.home/"另一个 位置"; other.mkdir()
        (self.home/".config/claudevm").mkdir(parents=True); (self.home/".config/claudevm/tools-folder").write_text(str(other/"工具"))
        found = self.call("t.prepare(['two'])")
        self.assertTrue(found["python"].startswith(str(other/"工具")), found)
        self.assertEqual("three\n", self.python("import gamma;print(gamma.VALUE)", found["python"]).stdout)

    def test_page_on_windows(self):
        self.slow = .05
        first = self.call("t.owner(dict(action='prepare',name='one'))")
        self.assertNotIn("error", first)
        for _ in range(200):
            now = self.call("t.owner(dict(action='status'))")
            if now["sets"][0]["state"] == "ready": break
            self.assertEqual([["one"]], [b["sets"] for b in now["busy"]] or [["one"]])
            time.sleep(.1)
        self.assertEqual([], self.call("t.status()['busy']")); self.assertGreater(now["free_mb"], 0)
        self.slow = 0
        (next(self.root.glob("packs/alpha-*"))/"alpha/data.bin").unlink()
        self.call("t.owner(dict(action='repair'))")
        for _ in range(100):
            if self.call("t.status()['sets'][0]['state']") == "ready": break
            time.sleep(.1)
        self.assertEqual("one\n", self.python("import alpha;print(alpha.VALUE)").stdout)
        self.add("beta", "3.0", {"beta.py": "VALUE='new'\n"}); self.write()
        self.call("t.prepare(['one'])")
        self.assertTrue(list(self.root.glob("packs/beta-2.0*")))
        self.call("t.owner(dict(action='tidy'))")
        self.assertFalse(list(self.root.glob("packs/beta-2.0*")))
        self.assertEqual("new\n", self.python("import beta;print(beta.VALUE)").stdout)
        self.assertIn("missing", self.call("t.owner(dict(action='remove',name='one'))")["sets"][0]["state"])
        self.assertIn("不认识", self.call("t.owner(dict(action='run'))")["error"])
        self.add("wrong", "1", {"wrong.py": ""}, wrong=True); self.sets["wrong"] = ["wrong"]; self.write()
        self.call("t.prepare(['wrong'])")
        self.assertEqual([["wrong"]], [f["sets"] for f in self.call("t.status()['failed']")])

    def test_only_names_and_versions(self):
        for bad in ("https://example.invalid/x.whl", "../x", "x @ https://example.invalid", "-r list", "--index-url=x", "x;import os", "", 5, "a b"):
            with self.subTest(bad):
                self.assertIn("写法不对", self.call(f"t.prepare([],[{bad!r}])").get("problem", "nothing"))
        self.assertIn("可用", self.call("t.prepare(['nothing'])")["problem"])

    def test_delivered_list_is_complete(self):
        text = SOURCE.read_text("utf8")
        begin = text.index('LIST = json.loads(r"""')+len('LIST = json.loads(r"""')
        listing = json.loads(text[begin:text.index('""")', begin)])
        for key, item in listing["sets"].items():
            self.assertTrue(item["title"] and item["use"] and set(item["show"]) <= set(item["packages"]) <= set(listing["packages"]), key)
        for name, row in listing["packages"].items():
            self.assertRegex(row["sha256"], "^[0-9a-f]{64}$"); self.assertTrue(row["license"], name)
            self.assertRegex(row["url"], r"^https://(files\.pythonhosted\.org/packages/.+\.whl|archive\.ubuntu\.com/ubuntu/pool/.+\.deb)$", name)


@unittest.skipUnless(sys.platform == "linux" and SOURCE, "runs in the workstation")
class Connected(Prepared):
    """The delivered bridge as Claude starts it, and the page on Windows over an ordinary socket pair. Windows itself is not there."""
    def setUp(self):
        super().setUp()
        self.base = self.home/".local/share/cvm-hostfiles"; (self.base/"queue").mkdir(parents=True)
        self.write(".local/share/cvm-hostfiles/toolbox.py")
        (self.base/"bridge.py").write_text(part("client.in").replace("PAIR_KEY", "00"*32), "utf8")

    def session(self, *asks):
        rows = [dict(jsonrpc="2.0", id=i, method=m, params=p) for i, (m, p) in enumerate((("initialize", {}), ("tools/list", {}), *asks))]
        out = subprocess.run([sys.executable, "-I", "-B", str(self.base/"bridge.py"), "--stdio"], input="".join(json.dumps(r)+"\n" for r in rows), capture_output=True, text=True, timeout=60, env={"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
        self.assertEqual("", out.stderr)
        return [r["result"] for r in sorted(map(json.loads, out.stdout.splitlines()), key=lambda r: r["id"])]

    def test_new_session_knows_without_being_told(self):
        hello, listed, made = self.session(("tools/call", dict(name="workstation_tools", arguments=dict(action="prepare", sets=["one"]))))
        self.assertIn("workstation_tools", hello["instructions"])
        text = {t["name"]: t["description"] for t in listed["tools"]}
        self.assertIn("Ready now: nothing yet.", text["workstation_tools"])
        python = json.loads(made["content"][0]["text"])["python"]
        (self.base/"queue/projects.json").write_text(json.dumps(dict(names=["合同 2026", "网站"]), ensure_ascii=False), "utf8")
        _, listed, wrong = self.session(("tools/call", dict(name="workstation_tools", arguments=dict(action="prepare", sets="one"))))
        text = {t["name"]: t["description"] for t in listed["tools"]}
        self.assertIn("Ready now: one.", text["workstation_tools"]); self.assertIn(python, text["workstation_tools"])
        self.assertIn('["合同 2026", "网站"]', text["search_files"])
        self.assertTrue(wrong["isError"]); self.assertIn("列表", wrong["content"][0]["text"])

    def test_damaged_list_of_projects_says_nothing(self):
        for bad in ("{", '{"names":"x"}', '{"names":[1]}'):
            (self.base/"queue/projects.json").write_text(bad)
            self.assertNotIn("Projects shared", {t["name"]: t["description"] for t in self.session()[1]["tools"]}["search_files"])

    def test_without_the_toolbox_nothing_is_promised(self):
        (self.base/"toolbox.py").unlink()
        hello, listed = self.session()
        self.assertNotIn("workstation_tools", hello["instructions"]+json.dumps(listed))

    def page(self, ask, guest=None):
        import socket
        host, guest = module("window_host.py"), guest or module("claude_window.py")
        guest.BASE, key = self.base, b"k"*32
        here, there = socket.socketpair()
        with here, there:
            def answer():
                with there:
                    try: guest.serve_one(there, key, None)
                    except Exception: pass
            worker = threading.Thread(target=answer); worker.start()
            try: return host.tools(here, key, ask)
            finally: worker.join(10)

    def test_page_on_windows_asks_the_workstation(self):
        with unittest.mock.patch.dict(os.environ, HOME=str(self.home)):
            self.assertEqual(["missing", "missing"], [r["state"] for r in self.page(dict(action="status"))["sets"]])
            self.page(dict(action="prepare", name="two"))
            for _ in range(100):
                now = self.page(dict(action="status"))
                if now["sets"][1]["state"] == "ready": break
                time.sleep(.1)
            self.assertEqual(["missing", "ready"], [r["state"] for r in now["sets"]])
            self.assertIn("没有名为", self.page(dict(action="prepare", name="x"))["error"])

    def test_older_helper_is_recognised(self):
        def without(text):
            older = text.replace("b'U',b'T',b'N',*SCALES", "b'U',*SCALES")
            self.assertNotEqual(text, older); return older
        old = module("claude_window.py", without)
        with self.assertRaises(Exception) as caught: self.page(dict(action="status"), old)
        self.assertEqual("Older", type(caught.exception).__name__)

    def test_delivered_and_taken_back_with_the_bridge(self):
        import tempfile as t
        helpers = module("helpers.py")
        home = Path(self.enterContext(t.TemporaryDirectory()))
        files = {"windows_files.py": part("client.in").encode(), "toolbox.py": SOURCE.read_bytes(), "helpers.py": b""}
        self.assertEqual(["bridge.py", "toolbox.py"], sorted(helpers.apply(home, files, set(), b"11"*32, "1.4", run=False)))
        base = helpers.base(home)
        self.assertEqual(SOURCE.read_bytes(), (base/"toolbox.py").read_bytes()); self.assertIn("toolbox.py", helpers.installed(home))
        self.assertEqual([], helpers.apply(home, files, set(), None, "1.4", run=False))
        helpers.undo(home, run=False)
        self.assertFalse((base/"toolbox.py").exists())


def part(name):
    """A source file, in the source tree or beside this test."""
    return next(p for p in (HERE/name, *HERE.glob("src/**/"+name)) if p.is_file()).read_text("utf-8-sig")


def module(name, change=lambda text: text):
    import types
    made = types.ModuleType(name[:-3]); made.__file__ = str(HERE/name)
    exec(compile(change(part(name)), name, "exec"), made.__dict__)
    return made


if __name__ == "__main__":
    unittest.main()
