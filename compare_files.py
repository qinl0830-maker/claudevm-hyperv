"""Speed and reliability of the file service, 1.1 against this version, with the same work.

Usage: python -B compare_files.py <1.1 source folder>
Real client, relay, host, named pipes and files on this PC. The socket between the machines is replaced, so the
numbers show the waiting inside the service, not the speed of a virtual machine.
"""
import json, statistics, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parent; sys.path.insert(0, str(ROOT/"test_native"))
import wire


def work(source):
    client, = (source/"src").rglob("client.in"); result = {}
    with tempfile.TemporaryDirectory(dir=ROOT.parent) as folder, wire.Lab(folder, source, client) as lab:
        a = lab.session(); value, error = a.call("create_directory", path="资料"); assert not error, (error, lab.lines[-3:])
        for i in range(12): assert not a.call("write_file", path=f"资料/{i}.md", text="内容 %d\n" % i * 200, expected="new")[1]
        for i in range(1500): (lab.projects/"资料"/f"大表-{i}.txt").write_text("填充 " * 2000, "utf-8")
        times = []
        for i in range(20): t = time.perf_counter(); value, error = a.call("read_file", path=f"资料/{i % 12}.md"); assert not error, error; times.append(time.perf_counter() - t)
        result["one_session_read_ms"] = round(statistics.median(times) * 1000)
        others = [lab.session() for _ in range(3)]
        def reads(s): return [s.call("read_file", path=f"资料/{i}.md")[1] for i in range(8)]
        with ThreadPoolExecutor(4) as pool:
            began = time.perf_counter(); errors = sum(pool.map(reads, others), [])
            result["three_sessions_24_reads_s"] = round(time.perf_counter() - began, 2); result["three_sessions_failed"] = sum(e is not None for e in errors)
            slow = pool.submit(a.call, "search_files", query="没有的字", content=True); time.sleep(0.15)
            began = time.perf_counter(); error = others[0].call("read_file", path="资料/1.md")[1]
            result["read_during_search_ms"] = round((time.perf_counter() - began) * 1000); result["read_during_search_failed"] = error is not None
            slow.result(); result["search_s"] = round(time.perf_counter() - began + 0.15, 1)
        result["stand_ins"] = lab.missing
    return result


if __name__ == "__main__":
    with ThreadPoolExecutor(2) as pool:
        old, new = pool.submit(work, Path(sys.argv[1]).resolve()), pool.submit(work, ROOT)
        print("1.1 ", json.dumps(old.result(), ensure_ascii=False)); print("now ", json.dumps(new.result(), ensure_ascii=False))
