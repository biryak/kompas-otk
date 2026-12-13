"""Plan 09 item 2.5: a groove (ГОСТ 8820), a thread undercut (ГОСТ 10549) or a keyway (ГОСТ 23360) on a shaft in ONE
call, sized by the server's own ГОСТ tables (gost.py) and drawn as POLYNOM's methods draw them (gost_build.py)."""

from __future__ import annotations

import math
from typing import Any

from .. import gost_build
from ..errors import Code, KompasMcpError
from .com_base import cast, normal_at, try_cast
from .com_stage import plane_frame, sketch_frame

KINDS = ("groove", "undercut", "keyway")


class GostOps:
    """Mixin for ComBackend: typical elements by the ГОСТ tables."""

    def _shaft_face(self, ctx: dict[str, Any], face: str) -> dict[str, Any]:
        """The cylinder of a shaft turned about the model X axis (the server's rule for bodies of revolution): its
        radius and its span along X. Any other cylinder is refused — the profile is drawn on XY about X."""
        f = try_cast(self._ref_obj(ctx, face), "IFace")
        if f is None or not f.IsCylinder:
            raise KompasMcpError(Code.VALIDATION, "a cylindrical face of the shaft is needed (topo: from select)")
        r = float(f.Radius)
        u0, u1, v0, v1 = f.ParamUMin, f.ParamUMax, f.ParamVMin, f.ParamVMax
        pts = []
        for u, v in ((u0, v0), (u0, v1), (u1, v0), (u1, v1), ((u0 + u1) / 2, (v0 + v1) / 2)):
            _, x, y, z = f.GetPoint(u, v)
            pts.append((float(x), float(y), float(z)))
        tol = 1e-4 * max(1.0, r)
        if any(abs(math.hypot(p[1], p[2]) - r) > tol for p in pts):
            raise KompasMcpError(Code.CAPABILITY_MISSING, "the cylinder's axis is not the model X axis",
                                 hint="build shafts about X with the sketch on XY (the server's rule for bodies of "
                                      "revolution); other axes are not supported yet")
        # KOMPAS's normal points out of the material (a bore's to the axis); normal_at: the normal AT the point (s73)
        _, px, py, pz = f.GetPoint(u0, (v0 + v1) / 2)
        _, ny, nz = normal_at(f, u0, (v0 + v1) / 2)
        dot = (ny * py + nz * pz) / max(math.hypot(py, pz), 1e-9)
        if abs(dot) < 0.9:
            raise KompasMcpError(Code.KOMPAS_ERROR, "cannot tell a shaft from a bore on this face",
                                 details={"point": [px, py, pz], "normal": [0.0, ny, nz]})
        outer = dot > 0
        xs = [p[0] for p in pts]
        return {"r": r, "x_min": min(xs), "x_max": max(xs), "outer": outer}

    def _local_sketch(self, ctx: dict[str, Any], plane: Any, segs: list[dict[str, Any]],
                      to3d: Any, name: str) -> Any:
        """A sketch on plane with segments given in local coordinates, mapped to the model by to3d(a, b) -> (x, y, z)
        and into the sketch by its own axes (read back from KOMPAS, so no plane's axis convention is assumed)."""
        mc = cast(ctx["part"], "IModelContainer")
        sk = mc.Sketchs.Add()
        sk.Plane = plane
        sk.Name = name
        sk.Update()
        fr = sketch_frame(cast(sk, "ISketch"))
        if not fr:
            raise KompasMcpError(Code.KOMPAS_ERROR, "the sketch's axes cannot be read")
        o, ex, ey = fr["_o"], fr["_x"], fr["_y"]

        def m(a: float, b: float) -> tuple[float, float]:
            p = to3d(a, b)
            d = [p[i] - o[i] for i in range(3)]
            return (sum(d[i] * ex[i] for i in range(3)), sum(d[i] * ey[i] for i in range(3)))
        ents = gost_build.to_sketch(segs, m)
        frag = sk.BeginEdit()
        try:
            dc = cast(cast(frag, "IKompasDocument2D").ViewsAndLayersManager.Views.ActiveView, "IDrawingContainer")
            for e in ents:
                self._draw(dc, e)
        finally:
            sk.EndEdit()
        return sk

    def part_gost_element(self, doc: str, kind: str, face: str, end: str = "left", thread: str | None = None,
                          version: int = 1, width: float | None = None, undercut_type: str = "1",
                          length: float | None = None, offset: float = 0.0, name: str = "",
                          rotation: float = 0.0) -> dict[str, Any]:
        if kind not in KINDS:
            raise KompasMcpError(Code.VALIDATION, f"kind: {' | '.join(KINDS)}")
        if version not in (1, 2) or undercut_type not in ("1", "1_narrow", "2"):
            raise KompasMcpError(Code.VALIDATION, "groove version 1|2; undercut type 1|1_narrow|2")
        if end not in ("left", "right"):
            raise KompasMcpError(Code.VALIDATION, "end: left (the face's end at smaller X) | right")

        def body(ctx: dict[str, Any]) -> dict[str, Any]:
            ctx["doc"] = doc
            sh = self._shaft_face(ctx, face)
            if not sh["outer"]:
                raise KompasMcpError(Code.CAPABILITY_MISSING, f"{kind} in a bore (hub) is not built yet",
                                     hint="select gives the sizes (kind=groove '<d> inner'); draw it by hand")
            r, d = sh["r"], 2 * sh["r"]
            s, x_e = (1.0, sh["x_min"]) if end == "left" else (-1.0, sh["x_max"])
            span = sh["x_max"] - sh["x_min"]
            if kind == "keyway":
                if not length:
                    raise KompasMcpError(Code.VALIDATION, "a keyway needs length (mm, from the key length row)")
                sz = gost_build.keyway_sizes(d, float(length))
                if offset + sz["length"] > span + 1e-6:
                    raise KompasMcpError(Code.VALIDATION, f"the keyway ({offset:g} + {sz['length']:g} mm) does not "
                                         f"fit on the face ({span:g} mm long)")
                nm = name or sz["name"]
                y0 = r - sz["t1"]
                th = math.radians(float(rotation))
                c, sn = math.cos(th), math.sin(th)             # backlog-next ПК2: the keyway turned about the axis
                if abs(rotation) < 1e-9:
                    pl = self._op_offset_plane(ctx, base="ZX", offset=y0, name=f"Пл. паза {nm}")
                    pf = plane_frame(pl)
                    if pf and pf["nearest_to_origin_mm"][1] < 0:      # the plane went to -Y: put it on the key side
                        p = cast(pl, "IPlane3DByOffset")
                        p.Direction = not p.Direction
                        cast(p, "IModelObject").Update()
                else:                                          # the tangent plane at that angle: three points
                    pl = self._op_aux(ctx, kind="three_points", name=f"Пл. паза {nm}", points=[
                        [0.0, y0 * c, y0 * sn], [1.0, y0 * c, y0 * sn], [0.0, y0 * c - sn, y0 * sn + c]])
                ctx["results"].append(pl)
                xs = (x_e + offset) if s > 0 else (x_e - offset - sz["length"])
                sk = self._local_sketch(ctx, pl, gost_build.slot(xs, sz["length"], sz["b"]),
                                        lambda a, b: (a, y0 * c - b * sn, y0 * sn + b * c), f"Эскиз {nm}")
                ctx["results"].append(sk)
                fr = sketch_frame(cast(sk, "ISketch"))
                up = fr is not None and (fr["_n"][1] * c + fr["_n"][2] * sn) > 0
                # a CUT with direction normal goes against the sketch normal (gap Г9: from ZX a cut went to -Y)
                cut = self._op_extrude(ctx, sketch=f"${len(ctx['results']) - 1}", op="cut", through=True,
                                       direction="reverse" if up else "normal", name=nm)
                ctx["results"].append(cut)
                used = {"b": sz["b"], "h": sz["h"], "t1": sz["t1"], "length": sz["length"],
                        "x_from": xs, "x_to": xs + sz["length"], "key": sz["key"]}
            else:
                if kind == "groove":
                    sz = gost_build.groove_sizes(d, int(version), width)
                else:
                    if not thread:
                        raise KompasMcpError(Code.VALIDATION, "an undercut needs thread, e.g. 'M20x1.5'")
                    sz = gost_build.undercut_sizes(thread, d, undercut_type)
                segs = gost_build.profile(sz["shape"], r, sz["h"], sz["b"], sz["rr"], sz["rr1"])
                reach = max(max(p[0] for p in (sg["p"], sg["q"])) for sg in segs)
                if reach > span + 1e-6:
                    raise KompasMcpError(Code.VALIDATION, f"the {kind} ({reach:g} mm along the axis) is longer "
                                         f"than the face ({span:g} mm)")
                nm = name or sz["name"]
                sk = self._local_sketch(ctx, self._plane(ctx, "XY"), segs,
                                        lambda a, b: (x_e + s * a, b, 0.0), f"Эскиз {nm}")
                ctx["results"].append(sk)
                cut = self._op_revolve(ctx, sketch=f"${len(ctx['results']) - 1}", axis="X", op="cut", name=nm)
                ctx["results"].append(cut)
                used = {k: sz[k] for k in ("b", "h", "rr", "rr1") if k in sz}
                used.update({k: sz[k] for k in ("d1", "df", "pitch") if k in sz})
                used["row"] = sz["row"]
                used["at_x"] = x_e
            extra = {"gost": {"kind": kind, "face_diameter": round(d, 4), "end": end, "sizes": used,
                              "source": sz["source"]}}
            if sz.get("warnings"):
                extra["warnings"] = sz["warnings"]
            return {"created": [cut], "extra": extra}

        return self._stage(doc, "part_gost_element", body, "volume_down")
