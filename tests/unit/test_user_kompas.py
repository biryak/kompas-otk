"""backends/com.user_kompas: the user's KOMPAS among a parallel run's own ones (perf 137910a P2)."""


def test_reads_mark_then_notes_then_processes():
    # the launch ends between the reads: mark read (since=100) before it is removed, the pid note read after it is
    # written — the own instance 9 is left out either way; the user's 1 stays
    from kompas_mcp.backends.com import user_kompas
    order = []
    procs, owned, since = user_kompas(lambda: order.append("since") or 100.0,
                                      lambda: order.append("owned") or {9},
                                      lambda: order.append("procs") or [{"pid": 1}, {"pid": 9}],
                                      lambda pid: 50.0)
    assert order == ["since", "owned", "procs"]
    assert [p["pid"] for p in procs] == [1] and owned == {9} and since == 100.0


def test_a_process_created_after_the_launch_began_is_left_out():
    from kompas_mcp.backends.com import user_kompas
    procs, _, _ = user_kompas(lambda: 100.0, lambda: set(), lambda: [{"pid": 1}, {"pid": 7}],
                              {1: 10.0, 7: 100.5}.get)
    assert [p["pid"] for p in procs] == [1]


def test_two_user_kompas_stay_two():
    from kompas_mcp.backends.com import user_kompas
    procs, _, _ = user_kompas(lambda: None, lambda: set(), lambda: [{"pid": 1}, {"pid": 2}], lambda pid: 1.0)
    assert [p["pid"] for p in procs] == [1, 2]
