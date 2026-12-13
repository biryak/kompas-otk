"""Т.6: replace «${X.candidates[i].topo}» (a face / edge picked by its place in a select's list — the order changes
with the server) by a select of that very object by its geometry, read from the pass's protocol.jsonl:
a face by a point on it, an edge by its start point + curve type + length (+ radius).

    python harden.py 02-vkladysh [--write]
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
KINDS = sys.argv[sys.argv.index("--kinds") + 1].split(",") if "--kinds" in sys.argv else ["face", "edge", "vertex"]
FROM = sys.argv[sys.argv.index("--from") + 1] if "--from" in sys.argv else "00"
REF = re.compile(r"\$\{(\w+)\.candidates\[(\d+)\]\.topo\}")


def runs():
    base = Path(os.environ["TEMP"]) / "kompas-mcp-tutorials" / lesson
    p = base / "protocol.jsonl" if (base / "protocol.jsonl").is_file() else base / "calls" / "protocol.jsonl"
    rows = [json.loads(x) for x in open(p, encoding="utf-8")]
    out, cur = [], []
    for r in rows:
        if r["step"] == 0 and cur:
            out.append(cur)
            cur = []
        cur.append(r)
    if cur:
        out.append(cur)
    return out


RUNS = runs()


def pass_run(calls):
    tools = [c["tool"] for c in calls]
    match = None
    for run in RUNS:
        if [r["tool"] for r in run] == tools[:len(run)]:
            match = run
    return match


def sel_for(cand, doc, kind):
    a = {"doc": doc, "kind": kind, "expect_count": 1}
    r = lambda v: [round(float(x), 6) for x in v]  # noqa: E731
    if kind == "face":
        a["at"] = r(cand["point"])
        if cand.get("surface_type"):
            a["surface_type"] = cand["surface_type"]
    elif kind == "edge":
        a["at"] = r(cand["start"])
        a["curve_type"] = cand["curve_type"]
        a["length_mm"] = round(float(cand["length_mm"]), 6)
        if cand.get("radius_mm") is not None:
            a["radius_mm"] = round(float(cand["radius_mm"]), 6)
    else:
        a["at"] = r(cand["point"])
    return a


total = changed_files = 0
for f in sorted((HERE / lesson).glob("[0-9]*.json")):
    if f.name < FROM:
        continue
    calls = json.loads(f.read_text(encoding="utf-8"))
    text = json.dumps(calls, ensure_ascii=False)
    if not REF.search(text):
        continue
    run = pass_run(calls)
    if run is None:
        print(f"{f.name}: no pass run matches — left as it is")
        continue
    sel_res = {}           # as-name -> (pass result, kind, doc)
    out = []
    n_here = 0
    for i, c in enumerate(calls):
        if c["tool"] == "select" and c.get("as") and i < len(run) and not run[i]["error"]:
            sel_res[c["as"]] = (run[i]["result"], c["args"].get("kind"), c["args"].get("doc"))
        body = json.dumps(c, ensure_ascii=False)
        refs = sorted(set(REF.findall(body)))
        for name, idx in refs:
            if name not in sel_res:
                continue
            res, kind, doc = sel_res[name]
            if kind not in KINDS:
                continue
            cands = res.get("candidates") or []
            if int(idx) >= len(cands):
                print(f"{f.name}[{i}]: {name}[{idx}] beyond the pass's {len(cands)} candidates")
                continue
            new = f"{name}_{idx}"
            out.append({"tool": "select", "args": sel_for(cands[int(idx)], doc, kind), "as": new,
                        "note": f"Т.6: {name}.candidates[{idx}] of the pass, by its geometry"})
            body = body.replace("${" + f"{name}.candidates[{idx}].topo" + "}", "${" + new + ".candidates[0].topo}")
            n_here += 1
        out.append(json.loads(body))
    if n_here:
        total += n_here
        changed_files += 1
        print(f"{f.name}: {n_here} references by place -> by geometry")
        if WRITE:
            f.write_text("[\n" + ",\n".join(" " + json.dumps(c, ensure_ascii=False) for c in out) + "\n]\n",
                         encoding="utf-8", newline="\n")
print(f"{total} references in {changed_files} files", "(written)" if WRITE else "(dry run)")
