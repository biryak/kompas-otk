"""perf c606c7d P3: the error-38 fallback of a tangent chain (s181) — every Update is counted, phase 2 runs on a long
chain, a refused set is not rebuilt back."""
from kompas_mcp.backends.com_part import refused_chain_fallback


class FakeFillet:
    """Builds a set when `ok(set)` says so; counts Update."""

    def __init__(self, ok):
        self.ok, self.BaseObjects, self.updates = ok, [], 0

    def Update(self):  # noqa: N802  (the COM name)
        self.updates += 1
        return self.ok(list(self.BaseObjects))


def test_one_bad_edge_is_left_out_in_phase_one():
    f = FakeFillet(lambda s: "x" not in s)
    objs, built = refused_chain_fallback(f, ["g1", "g2", "a", "x", "b"], 2)
    assert built and objs == ["g1", "g2", "a", "b"] and f.updates == 2      # b out (refused), then x out


def test_long_chain_reaches_phase_two_within_budget():
    bad = {"c3", "c9"}                       # two bad edges: no single removal builds
    f = FakeFillet(lambda s: not (bad & set(s)))
    chain = ["g"] + [f"c{i}" for i in range(20)]
    objs, built = refused_chain_fallback(f, chain, 1)
    assert f.updates <= 12 and built and not (bad & set(objs)) and objs[0] == "g", (f.updates, objs)


def test_nothing_builds_spends_at_most_the_budget():
    f = FakeFillet(lambda s: False)
    objs, built = refused_chain_fallback(f, ["g"] + list("abcdefghijklmn"), 1)
    assert not built and f.updates <= 12 and objs == ["g"]


def test_table_file_lines_must_be_three_numbers(tmp_path):
    """Protocol 54 (lesson 19): a 4th column was dropped silently; two numbers gave KOMPAS's bare error 54."""
    from kompas_mcp.backends.com_part import table_file_problems
    ok = tmp_path / "ok.txt"
    ok.write_text("0 0 0\n10\t20 0\n\n", encoding="utf-8")
    assert table_file_problems(str(ok)) is None
    four = tmp_path / "four.txt"
    four.write_text("0 0 0 5\n10 0 0 6\n", encoding="utf-8")
    assert "line 1 has 4 numbers" in table_file_problems(str(four))
    semi = tmp_path / "semi.txt"
    semi.write_text("1;2;3\n", encoding="utf-8")
    assert "numbers with a point" in table_file_problems(str(semi))


class FakeCylFace:
    """U in 0..1 over `span` degrees of a cylinder of radius 10 round Z; V is z."""

    def __init__(self, span):
        self.span, self.ParamUMin, self.ParamUMax = span, 0.0, 1.0

    def GetPoint(self, u, v):  # noqa: N802  (the COM name)
        import math
        a = math.radians(self.span * u)
        return True, 10 * math.cos(a), 10 * math.sin(a), v


def test_a_sector_face_spans_its_own_angle():
    """Protocol 57 (lesson 2, B63–B64): a sector face read 360° per its U range — 1 % was 3.6° where it was 0.45°."""
    from kompas_mcp.backends.com_part import face_turn_deg
    assert abs(face_turn_deg(FakeCylFace(45.0), 0.0) - 45.0) < 1e-6
    assert abs(face_turn_deg(FakeCylFace(180.0), 0.0) - 180.0) < 1e-6
    assert abs(face_turn_deg(FakeCylFace(360.0), 0.0) - 360.0) < 1e-6
