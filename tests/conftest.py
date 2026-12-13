import pytest


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    """Never touch the user's real audit log / material cache from tests."""
    monkeypatch.setenv("KOMPAS_MCP_AUDIT_DIR", str(tmp_path / "audit"))
    monkeypatch.setenv("KOMPAS_MCP_MATERIALS_SEEN", str(tmp_path / "seen.json"))
    monkeypatch.setenv("KOMPAS_MCP_DENSITY_TABLE", str(tmp_path / "no-such-GRAPHIC.DNS"))   # not this PC's table


def pytest_collection_modifyitems(config, items):
    """Unit and contract tests: an unraisable warning (an unclosed sqlite connection, a file left open) is an error,
    so a leaked handle is caught in the commit that adds it (perf 96fa8ce: thread.db / tolerance.db were left open
    by `with sqlite3.connect()`, which closes the transaction, not the connection; the gen_py lock file on a
    time-out). Live tests are left out: pywin32
    can raise such warnings while COM objects are collected."""
    for item in items:
        if "integration" not in item.nodeid.replace("\\", "/").split("/"):
            item.add_marker(pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning"))
            item.add_marker(pytest.mark.filterwarnings("error::ResourceWarning"))   # hidden by default otherwise
