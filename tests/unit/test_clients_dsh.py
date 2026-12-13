"""DeepSeek Harness: kompas-mcp connect dsh writes one insert row of @deepseek-ai/dsh-mcp-client into the profile's
Cordis patch file between marker comments (fake home; no real config touched)."""
import pytest

from kompas_mcp import clients
from kompas_mcp.clients import CLIENTS, connect, disconnect, dsh_row, entry, main, status

VALUE = entry(r"D:\Проекты;E:\CAD's", command=r"C:\tools\kompas-mcp.exe")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("DSH_HOME", raising=False)
    monkeypatch.delenv("KOMPAS_MCP_DSH_PROFILE", raising=False)
    monkeypatch.setattr(clients.shutil, "which", lambda cmd: None)
    return tmp_path


def test_row_is_valid_yaml_with_the_plugin_fields():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(dsh_row(VALUE))
    row = doc[0]["insert"][0]
    assert row["id"] == "mcp-kompas" and row["name"] == "@deepseek-ai/dsh-mcp-client"
    cfg = row["config"]
    assert cfg["serverName"] == "kompas" and cfg["transport"] == "stdio" and cfg["args"] == ["serve"]
    assert cfg["command"] == r"C:\tools\kompas-mcp.exe"
    assert cfg["env"] == {"KOMPAS_MCP_ROOTS": r"D:\Проекты;E:\CAD's"}
    assert cfg["toolCallTimeoutMs"] >= 600_000


def test_connect_keeps_the_users_patch_and_disconnects_cleanly(home):
    c = CLIENTS["dsh"]
    assert c.find() is None and status(c) == "not found"
    (home / ".dsh").mkdir()
    cfg = home / ".dsh" / "profiles" / "web" / "cordis.patch.yml"
    assert c.find() == cfg and status(c) == "found"
    cfg.parent.mkdir(parents=True)
    mine = "# my patch\n- id: system-prompt\n  config:\n    persona: 'x'\n"
    cfg.write_text(mine, encoding="utf-8")
    assert connect(c, VALUE) == "registered" and status(c) == "registered"
    assert connect(c, VALUE) == "registered"                          # idempotent: one block
    text = cfg.read_text(encoding="utf-8")
    assert text.startswith(mine) and text.count("mcp-kompas") == 1
    assert (cfg.parent / "cordis.patch.yml.bak-kompas-mcp").read_text(encoding="utf-8") == mine
    assert disconnect(c) == "removed" and cfg.read_text(encoding="utf-8") == mine
    assert disconnect(c) == "not registered"


def test_not_a_list_is_refused_and_profile_option(home, capsys):
    (home / ".dsh" / "profiles" / "cli").mkdir(parents=True)
    cfg = home / ".dsh" / "profiles" / "cli" / "cordis.patch.yml"
    cfg.write_text("plugins:\n  a: 1\n", encoding="utf-8")
    assert main(["dsh", "--dsh-profile", "cli", "--roots", "D:/CAD"]) == 1
    assert "not a YAML list" in capsys.readouterr().err
    cfg.write_text("[]\n", encoding="utf-8")
    assert main(["dsh", "--dsh-profile", "cli", "--roots", "D:/CAD"]) == 0
    assert cfg.read_text(encoding="utf-8").lstrip().startswith("# >>> kompas-mcp")
