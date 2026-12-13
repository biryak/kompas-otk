"""Т.6: mark the calls that failed in the pass ("pass_failed": true) — the pass stopped that file there and went on
with the next one; the replay does the same. The outcome of each call is taken from the file's own .out (the output of
its LAST run, lessons 06–12) or, without one, from protocol.jsonl: the last run whose (tool, note) pairs match the
file's calls (tools alone matched other files of the same shape).

    python annotate.py 02-vkladysh [--write]
"""
import json
import os
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parents[2] / "tests" / "integration" / "tutorials"
lesson = sys.argv[1]
WRITE = "--write" in sys.argv
base = Path(os.environ["TEMP"]) / "kompas-mcp-tutorials" / lesson
p = base / "protocol.jsonl" if (base / "protocol.jsonl").is_file() else base / "calls" / "protocol.jsonl"
rows = [json.loads(x) for x in open(p, encoding="utf-8")]
runs, cur = [], []
for r in rows:
    if r["step"] == 0 and cur:
        runs.append(cur)
        cur = []
    cur.append(r)
if cur:
    runs.append(cur)
LINE = re.compile(r"^\[(\d+)\] (\w+) (ERROR|ok) ")


def outcome_from_out(f):
    o = base / "calls" / (f.stem + ".out")
    if not o.is_file():
        return None
    res = {}
    for line in o.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(line)
        if m:
            res[int(m.group(1))] = m.group(3) == "ERROR"
    return res


def outcome_from_protocol(calls):
    sig = [(c["tool"], c.get("note")) for c in calls]
    match = full = None
    for run in runs:
        if [(r["tool"], r.get("note")) for r in run] == sig[:len(run)]:
            match = run
            if len(run) == len(sig):
                full = run
    match = full or match
    return None if match is None else {i: bool(r["error"]) for i, r in enumerate(match)}


marked = unmatched = 0
for f in sorted(HERE.joinpath(lesson).glob("[0-9]*.json")):
    calls = json.loads(f.read_text(encoding="utf-8"))
    for c in calls:
        c.pop("pass_failed", None)
    res = outcome_from_out(f)
    src = ".out"
    if res is None:
        res, src = outcome_from_protocol(calls), "protocol"
    if res is None:
        print(f"{f.name}: no pass outcome found")
        unmatched += 1
        continue
    hit = [i for i, err in res.items() if err and i < len(calls) and not calls[i].get("allow_error")]
    for i in hit:
        calls[i]["pass_failed"] = True
    if hit:
        marked += len(hit)
        print(f"{f.name}: failed in the pass ({src}): {hit}")
    if WRITE:
        f.write_text("[\n" + ",\n".join(" " + json.dumps(c, ensure_ascii=False) for c in calls) + "\n]\n",
                     encoding="utf-8", newline="\n")
print(f"{marked} marked, {unmatched} files without an outcome", "(written)" if WRITE else "(dry run)")
