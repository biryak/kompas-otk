"""perf audit (G): «Перестроить чертеж?» answered by a UIA press (mode uia) against KOMPAS answering itself
(HideMessage = Yes around the activation, mode hide). Per round: the model's depth changes, the model is saved, its
open drawing is activated; then 8 s to see whether this own KOMPAS dies. One line of JSON per round; exits at a crash.
    python pa_g_rate.py MODE ROUNDS KIND   (KIND: part | sheet)"""
import json, os, sys, threading, time
sys.path.insert(0, os.path.join(os.getcwd(), "spikes"))
from spikekit import backend, tmpdir  # noqa: E402
mode, rounds, kind = sys.argv[1], int(sys.argv[2]), sys.argv[3]
be = backend(2200 + os.getpid() % 1000)
import pythoncom, win32com.client  # noqa: E402
from kompas_mcp.backends import com_own  # noqa: E402
from kompas_mcp.backends.com import cast  # noqa: E402
pid, created = com_own._OWN[0][2], com_own._OWN[0][3]
t = tmpdir("pa_g_")
h = be.doc_create("part")["document"]["doc"]
if kind == "sheet":
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_sheet_metal(h, "body", sketch=sk, thickness=1, radius=1, k_factor=0.4)
    e = be.select(h, {"kind": "edge", "at": [30, 40, 1], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "bend", edges=[e], length=20, angle=90)
    fl_face = be.select(h, {"kind": "face", "at": [30, 20, 0], "expect_count": 1})["candidates"][0]["topo"]
    be.part_sheet_metal(h, "unfold", unfold=True, face=fl_face)
    be.part_sheet_metal(h, "unfold", unfold=False)
    top = be.select(h, {"kind": "face", "at": [30, 20, 1], "expect_count": 1})["candidates"][0]["topo"]
    feat = be.part_hole(h, top, at=[15, 15, 1], diameter=5, through=True)["created"][0]
else:
    sk = be.sketch_create(h, "XY", [{"type": "rect", "x": 0, "y": 0, "w": 60, "h": 40}])["created"][0]
    be.part_extrude(h, sk, depth=10, name="Тело")
    top = be.select(h, {"kind": "face", "at": [30, 20, 10], "expect_count": 1})["candidates"][0]["topo"]
    feat = be.part_hole(h, top, at=[15, 15, 10], diameter=5, through=True)["created"][0]
mp = os.path.join(t, "m.m3d")
h = be.doc_save(h, mp)["document"]["doc"]
dh = be.doc_create("drawing", {"format": "A3"})["document"]["doc"]
views = ["front", "top", "left"]
vnum = be.drw_create_views(dh, mp, views, x=120, y=200)["views"][0]["number"]
if kind == "sheet":
    be.drw_create_views(dh, mp, ["flat"], alone=True, main="top", x=320, y=100)
dh = be.doc_save(dh, os.path.join(t, "d.cdw"))["document"]["doc"]
app = be.app()
print(json.dumps({"setup": True, "pid": pid, "mode": mode, "kind": kind}), flush=True)

def alive():
    return com_own._same(pid, created)

for k in range(rounds):
    md = be._resolve(h)[0]
    cast(md, "IKompasDocument").Active = True
    be.feature_edit(h, feat, exclude=bool(k % 2 == 0))         # the hole out / back: the model changes
    h = be.doc_save(h)["document"]["doc"]
    dh = be.doc_save(dh)["document"]["doc"]
    dd = be._resolve(dh)[0]
    d_before = bool(cast(dd, "IKompasDocument").Changed)
    t0 = time.monotonic(); box = None; answered = []
    if mode == "hide":
        with be._answering(app, 1):                       # ksHideMessageYes: KOMPAS answers itself
            cast(dd, "IKompasDocument").Active = True
    else:
        stream = pythoncom.CoMarshalInterThreadInterfaceInStream(pythoncom.IID_IDispatch, dd._oleobj_)
        def act():
            pythoncom.CoInitialize()
            try:
                x = win32com.client.Dispatch(pythoncom.CoGetInterfaceAndReleaseStream(stream, pythoncom.IID_IDispatch))
                x.Active = True
            except Exception as ex:  # noqa: BLE001
                print(json.dumps({"thread_error": repr(ex)[:120]}), flush=True)
        th = threading.Thread(target=act, daemon=True); th.start()
        end = time.monotonic() + 8
        while time.monotonic() < end and not answered:
            if com_own._modal_up(pid):
                box = round(time.monotonic() - t0, 2)
                time.sleep(0.4)
                answered = be._answer_rebuild_boxes()
            else:
                time.sleep(0.1)
        th.join(10)
    t_act = round(time.monotonic() - t0, 2)
    end = time.monotonic() + 8
    while time.monotonic() < end and alive():
        time.sleep(0.25)
    try:
        coll = be._views(be._resolve(dh)[0])
        vh = sum(int(cast(coll.View(i), "IView").ObjectCount) for i in range(coll.Count))
    except Exception:  # noqa: BLE001
        vh = None
    try:
        d_after = bool(cast(be._resolve(dh)[0], "IKompasDocument").Changed)
    except Exception:  # noqa: BLE001
        d_after = None
    row = {"d_changed": [d_before, d_after], "round": k, "mode": mode, "objects": vh, "box_at_s": box, "answered": answered, "activate_s": t_act, "alive_8s": alive()}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    if not row["alive_8s"]:
        os._exit(7)
    if com_own._modal_up(pid):                               # a box left: answered so the next round is clean
        be._answer_rebuild_boxes()
com_own.quit_own_fast()
os._exit(0)
