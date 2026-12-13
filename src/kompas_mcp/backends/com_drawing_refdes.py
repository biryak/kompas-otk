"""Designators on the assembly drawing of a printed board unit (plan 10-И П3, ГОСТ 2.109 / 2.702 practice): the
designator of every component («Обозначение» of the instance, set by the board from IDF) written as a text in the
centre of the component's box projected onto the view, on the layer «Позиционные обозначения»."""

from __future__ import annotations

import os
from typing import Any

from ..errors import Code, KompasMcpError
from .com_base import cast, clean

REFDES_LAYER = "Позиционные обозначения"
REFDES_HEIGHT = 2.5                  # sheet mm
ksAlCentre = 1
CHAR_W = 0.72                       # s264c: «VD1» at 2.5 mm is 5.34 mm wide, 3.69 mm high
BOX_H = 1.48
GAP = 0.5                           # sheet mm between a small body and its designator above it


class DrawingRefdesOps:
    """Mixin for ComBackend: drw_add_positions(refdes=…). Relies on drw_draw (frame check, layers, one undo) and the
    associative view's projection (IAssociationView.GetProjectionPoint, as the position leaders)."""

    def _refdes_components(self, path: str, side: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Components of the view's assembly with a designator: box corners (assembly mm), board side by the
        component's Z axis (top: up). The assembly is read where it is open, else opened hidden read-only."""
        m = self._open_by_path(path)
        opened = None
        if m is None:
            opened = self.app().Documents.Open(path, False, True)
            if opened is None:
                raise KompasMcpError(Code.NOT_FOUND, f"could not open the view's assembly {os.path.basename(path)}")
            m = opened
        try:
            parts = cast(m, "IKompasDocument3D").TopPart.Parts
            out, other_side = [], []
            for i in range(int(parts.Count)):
                p7 = cast(parts.Item(i), "IPart7")
                ref = clean(p7.Marking)
                if not ref:
                    continue
                zz = float(list(cast(p7.Placement, "IPlacement3D").GetMatrix3D())[10])
                if (side == "top") != (zz >= 0):
                    other_side.append(ref)
                    continue
                ok, *g = p7.GetGabarit(True, True)
                if not ok:
                    continue
                out.append({"ref": ref, "box": [float(c) for c in g]})
            return out, other_side
        finally:
            if opened is not None:
                opened.Close(0)

    def _add_refdes(self, doc: str, view: int, side: str) -> dict[str, Any]:
        if side not in ("top", "bottom"):
            raise KompasMcpError(Code.VALIDATION, "refdes: top | bottom (the side of the board the view shows)")
        d, _ = self._drawing(doc)
        base = self._views(d).ViewByNumber(int(view))
        if base is None:
            raise KompasMcpError(Code.NOT_FOUND, f"view {view} not found", hint="inspect_model lists the views")
        av = self._model_view(base)
        src = clean(av.SourceFileName) if av is not None else ""
        if not src.lower().endswith(".a3d"):
            raise KompasMcpError(Code.VALIDATION, "refdes needs an associative view of the board ASSEMBLY",
                                 hint="drw_create_views from the saved assembly made by asm_add_component(IDF)")
        comps, other = self._refdes_components(src, side)
        if not comps:
            raise KompasMcpError(Code.NOT_FOUND, f"no component with a designator on the {side} side",
                                 hint="designators are the components' «Обозначение» (asm_add_component with an "
                                      "IDF board writes them)", details={"other_side": other[:20]})
        v = cast(base, "IView")
        scale = float(v.Scale) or 1.0
        vx, vy = float(v.X), float(v.Y)
        texts, small, boxes, bodies = [], [], [], []
        for c in comps:
            x0, y0, z0, x1, y1, z1 = c["box"]
            pts = []
            for x in (x0, x1):
                for y in (y0, y1):
                    for z in (z0, z1):
                        ok_, xv, yv = av.GetProjectionPoint(x, y, z)
                        if ok_:
                            pts.append((vx + float(xv) * scale, vy + float(yv) * scale))
            if not pts:
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            bw, bh = max(xs) - min(xs), max(ys) - min(ys)
            bodies.append((c["ref"], min(xs), min(ys), max(xs), max(ys)))
            tw, th = len(c["ref"]) * REFDES_HEIGHT * CHAR_W, REFDES_HEIGHT * BOX_H
            turn = tw > bw and bh > bw and tw <= bh   # a tall narrow body: the text along it, as a human writes
            if turn:
                tw, th = th, tw
            ty = cy - (0 if turn else REFDES_HEIGHT / 2)
            if tw > bw or th > bh:              # pass 66 C-6: a text over a smaller body hides it: above the body
                small.append(c["ref"])
                turn, tw, th = False, len(c["ref"]) * REFDES_HEIGHT * CHAR_W, REFDES_HEIGHT * BOX_H
                # above; when a neighbour's designator is there already, below (a row of small bodies, F-B7)
                for cy in (max(ys) + GAP + th / 2, min(ys) - GAP - th / 2):
                    probe = ("?", cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2)
                    if not any("?" in pair for pair in overlaps([*boxes, probe])):
                        break
                else:
                    cy = max(ys) + GAP + th / 2
                ty = cy - REFDES_HEIGHT / 2
            boxes.append((c["ref"], cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2))
            t = {"type": "text", "x": round(cx + (REFDES_HEIGHT / 2 if turn else 0), 3), "y": round(ty, 3),
                 "text": c["ref"], "height": REFDES_HEIGHT, "layer": REFDES_LAYER}
            if turn:
                t["angle"] = 90.0
            texts.append(t)
        r = self.drw_draw(doc, int(view), texts)
        refs = {x["ref"] for x in r["drawn"]}
        dt = cast(base, "IDrawingContainer").DrawingTexts
        for k in range(int(dt.Count)):           # centred on the box centre (drw_draw anchors a text at its left)
            t = dt.DrawingText(k)
            if int(cast(t, "IDrawingObject").Reference) in refs:
                t = cast(t, "IDrawingText")
                t.Allocation = ksAlCentre
                t.Update()
        res: dict[str, Any] = {"backend": "com", "doc": doc, "view": int(view), "side": side,
                               "refdes": len(r["drawn"]), "layer": REFDES_LAYER,
                               "drawn": [{"text": t["text"], "ref": x["ref"]} for t, x in zip(texts, r["drawn"],
                                                                                             strict=True)],
                               "note": "the picture: view_capture; delete: drw_view_edit(delete=[ref])"}
        if other:
            res["other_side"] = len(other)
        if small:
            res["above_body"] = small
            res["above_note"] = ("the body is smaller than its designator: the text is above the body (below it when "
                                 "a neighbour's designator is above), not on it")
        on_body = sorted({f"{a} → {b}" for a, b in covers(boxes, bodies)})
        if on_body:                             # a designator moved above a small body lies on a neighbour's outline
            res["on_other_body"] = on_body
            res["on_other_body_note"] = "these designators cover another component's body: move them (drw_view_edit)"
        over = overlaps(boxes)
        if over:                                # pass 66 C-7: texts over one another were not said
            res["overlapping"] = over
            res["overlap_note"] = "these designators cover one another: move one of each pair (drw_view_edit)"
        return res


def covers(texts: list[tuple[str, float, float, float, float]], bodies: list[tuple[str, float, float, float, float]]
           ) -> list[tuple[str, str]]:
    """(designator, other component) pairs where a designator box lies on the projected box of ANOTHER component."""
    out = []
    for r, x0, y0, x1, y1 in texts:
        for b, bx0, by0, bx1, by1 in bodies:
            if b != r and x0 < bx1 and bx0 < x1 and y0 < by1 and by0 < y1:
                out.append((r, b))
    return out


def overlaps(boxes: list[tuple[str, float, float, float, float]]) -> list[list[str]]:
    """Pairs of designator boxes (ref, x0, y0, x1, y1) that overlap, sorted along x (sheet mm)."""
    bs = sorted(boxes, key=lambda b: b[1])
    out = []
    for i, a in enumerate(bs):
        for b in bs[i + 1:]:
            if b[1] >= a[3]:
                break
            if b[2] < a[4] and a[2] < b[4]:
                out.append(sorted([a[0], b[0]]))
    return sorted(out)
