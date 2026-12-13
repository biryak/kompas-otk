"""kompas-mcp connect / disconnect: client configs in a fake home (no real client config is touched)."""

import json
import tomllib

import pytest

from kompas_mcp import clients
from kompas_mcp.clients import CLIENTS, connect, disconnect, entry, main, status

CYR = "\u041f\u0440\u043e\u0435\u043a\u0442\u044b"          # «Проекты»: configs of Russian users have Cyrillic


@pytest.fixture
def home(tmp_path, monkeypatch):
    for var, sub in (("USERPROFILE", "home"), ("APPDATA", "home/AppData/Roaming"),
                     ("LOCALAPPDATA", "home/AppData/Local")):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("KOMPAS_MCP_ROOTS", raising=False)
    monkeypatch.setattr(clients.shutil, "which", lambda cmd: None)      # no claude/codex/gemini CLIs
    return tmp_path / "home"


VALUE = entry(f"D:\\{CYR}", command="C:\\tools\\kompas-mcp.exe")


def test_claude_desktop_windows_package_layout_wins(home):
    classic = home / "AppData/Roaming/Claude"
    classic.mkdir(parents=True)                                       # exists, but holds no config
    pkg = home / "AppData/Local/Claude-Data/claude_x"
    pkg.mkdir(parents=True)
    cfg = pkg / "claude_desktop_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x.exe", "args": ["a"]}}, "s": CYR},
                              ensure_ascii=False), encoding="utf-8")
    c = CLIENTS["claude-desktop"]
    assert c.find() == cfg and status(c) == "found"
    assert connect(c, VALUE) == "registered" and status(c) == "registered"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["s"] == CYR and data["mcpServers"]["other"]["args"] == ["a"]
    assert data["mcpServers"]["kompas"] == VALUE
    assert not (classic / "claude_desktop_config.json").exists()
    bak = pkg / "claude_desktop_config.json.bak-kompas-mcp"
    assert "kompas" not in bak.read_text(encoding="utf-8")
    connect(c, VALUE)                                                  # second run keeps the first backup
    assert "kompas" not in bak.read_text(encoding="utf-8")
    assert disconnect(c) == "removed" and disconnect(c) == "not registered"
    assert json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"] == {"other": {"command": "x.exe", "args": ["a"]}}


def test_claude_desktop_classic_and_absent(home):
    assert CLIENTS["claude-desktop"].find() is None and status(CLIENTS["claude-desktop"]) == "not found"
    (home / "AppData/Roaming/Claude").mkdir(parents=True)
    c = CLIENTS["claude-desktop"]
    connect(c, VALUE)
    assert json.loads((home / "AppData/Roaming/Claude/claude_desktop_config.json").read_text())["mcpServers"]["kompas"]


def test_vscode_servers_key_and_jsonc_untouched(home):
    user = home / "AppData/Roaming/Code/User"
    user.mkdir(parents=True)
    c = CLIENTS["vscode"]
    connect(c, VALUE)
    srv = json.loads((user / "mcp.json").read_text())["servers"]["kompas"]
    assert srv["type"] == "stdio" and srv["command"] == VALUE["command"] and srv["args"] == ["serve"]
    jsonc = '{\n  // my servers\n  "servers": {}\n}\n'
    (user / "mcp.json").write_text(jsonc)
    with pytest.raises(ValueError, match="--print"):
        connect(c, VALUE)
    assert (user / "mcp.json").read_text() == jsonc
    assert status(c).startswith("found (config is not plain JSON")


def test_cursor_windsurf_lmstudio_gemini_use_mcpservers(home):
    for d in (".cursor", ".codeium/windsurf", ".lmstudio", ".gemini"):
        (home / d).mkdir(parents=True)
    (home / ".gemini/settings.json").write_text('{"theme": "Dracula"}')
    for cid in ("cursor", "windsurf", "lmstudio", "gemini"):
        assert connect(CLIENTS[cid], VALUE) == "registered", cid
        assert json.loads(CLIENTS[cid].find().read_text(encoding="utf-8"))["mcpServers"]["kompas"] == VALUE
    assert json.loads((home / ".gemini/settings.json").read_text())["theme"] == "Dracula"


def test_codex_toml(home):
    (home / ".codex").mkdir()
    cfg = home / ".codex/config.toml"
    cfg.write_text('model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "x"\n', encoding="utf-8")
    c = CLIENTS["codex"]
    connect(c, VALUE)
    connect(c, entry("E:\\CAD", "read-only", command=VALUE["command"]))          # replaces, not duplicates
    t = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert t["model"] == "gpt-5" and t["mcp_servers"]["other"] == {"command": "x"}
    k = t["mcp_servers"]["kompas"]
    assert k["command"] == VALUE["command"] and k["args"] == ["serve"] and k["startup_timeout_sec"] == 60
    assert k["env"] == {"KOMPAS_MCP_ROOTS": "E:\\CAD", "KOMPAS_MCP_PROFILE": "read-only"}
    assert status(c) == "registered" and disconnect(c) == "removed"
    t = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert "kompas" not in t["mcp_servers"] and t["mcp_servers"]["other"] == {"command": "x"}


def test_claude_code_uses_its_cli(home, monkeypatch):
    calls = []

    class R:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(clients.shutil, "which", lambda cmd: "C:\\bin\\claude.cmd" if cmd == "claude" else None)
    monkeypatch.setattr(clients, "_run", lambda *a: calls.append(a) or R())
    assert status(CLIENTS["claude-code"]) == "found" and not calls                  # no CLI start for a listing
    (home / ".claude.json").write_text('{"mcpServers": {"kompas": {}}}')
    assert status(CLIENTS["claude-code"]) == "registered" and not calls
    assert connect(CLIENTS["claude-code"], VALUE) == "registered"
    assert calls[-1][1:] == ("mcp", "add", "kompas", "-s", "user", "-e", f"KOMPAS_MCP_ROOTS=D:\\{CYR}", "--",
                             VALUE["command"], "serve")


def test_cli_list_print_all(home, capsys):
    (home / ".cursor").mkdir()
    assert main(["--list"]) == 0
    rows = dict(line.split("\t")[:2] for line in capsys.readouterr().out.splitlines())
    assert rows["cursor"] == "found" and rows["windsurf"] == "not found" and len(rows) == len(CLIENTS)
    assert main(["--print", "--roots", "D:\\CAD"]) == 0
    assert json.loads(capsys.readouterr().out)["mcpServers"]["kompas"]["env"] == {"KOMPAS_MCP_ROOTS": "D:\\CAD"}
    assert main(["--all", "--roots", "D:\\CAD", "--command", "k.exe"]) == 0                # only clients found
    assert "cursor: registered" in capsys.readouterr().out
    assert main(["windsurf"]) == 1 and "not found" in capsys.readouterr().err
    assert main(["nosuch"]) == 2 and main(["cursor", "--profile", "power"]) == 2
    assert main(["--all"], remove=True) == 0 and status(CLIENTS["cursor"]) == "found"


def test_backup_is_reported_and_removed_on_request(home, capsys):
    import kompas_mcp.clients as cl
    (home / ".cursor").mkdir()
    cfg = home / ".cursor" / "mcp.json"
    cfg.write_text('{"mcpServers": {"other": {"command": "x", "env": {"API_KEY": "k"}}}}', encoding="utf-8")
    assert cl.main(["cursor", "--roots", "C:/fake"]) == 0
    bak = cl.backup_of(cfg)
    assert bak.exists() and str(bak) in capsys.readouterr().out
    assert not cfg.with_name(cfg.name + ".tmp-kompas-mcp").exists()
    assert cl.main(["cursor", "--remove-backups"], remove=True) == 0
    assert not bak.exists() and "backup of its config deleted" in capsys.readouterr().out


def test_claude_code_in_the_desktop_app_without_cli(home):
    """The Claude desktop app's Code tab has no `claude` on PATH but reads user-scope servers from ~/.claude.json:
    connect writes there, keeps everything else, backs the file up; disconnect removes only kompas."""
    c = CLIENTS["claude-code"]
    assert c.find() is None and status(c) == "not found"           # neither CLI nor ~/.claude.json
    cfg = home / ".claude.json"
    cfg.write_text(json.dumps({"numStartups": 7, "projects": {"D:/p": {"x": 1}},
                               "mcpServers": {"freecad": {"type": "stdio", "command": "uvx"}}}), encoding="utf-8")
    assert status(c) == "found"
    assert connect(c, VALUE) == "registered"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["mcpServers"]["kompas"] == {"type": "stdio", **VALUE}
    assert data["mcpServers"]["freecad"] == {"type": "stdio", "command": "uvx"}
    assert data["numStartups"] == 7 and data["projects"] == {"D:/p": {"x": 1}}
    # no full copy of ~/.claude.json (account, projects, other servers' keys) outlives a write that read back
    assert not (home / ".claude.json.bak-kompas-mcp").exists() and status(c) == "registered"
    assert disconnect(c) == "removed"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert "kompas" not in data["mcpServers"] and "freecad" in data["mcpServers"]


def test_claude_code_file_backup_is_reported_and_removed(home, capsys):
    cfg = home / ".claude.json"
    cfg.write_text('{"mcpServers": {}}', encoding="utf-8")
    assert main(["claude-code", "--roots", "D:/CAD"]) == 0
    assert not (home / ".claude.json.bak-kompas-mcp").exists()           # removed right after the write
    (home / ".claude.json.bak-kompas-mcp").write_text("{}", encoding="utf-8")   # left by 0.7.1
    capsys.readouterr()
    assert main(["claude-code", "--remove-backups"], remove=True) == 0
    assert "backup of its config deleted" in capsys.readouterr().out
    assert not (home / ".claude.json.bak-kompas-mcp").exists()


def test_control_characters_are_refused(home, capsys):
    (home / ".cursor").mkdir()
    assert main(["cursor", "--roots", "D:/a\nb"]) == 2
    assert "control character" in capsys.readouterr().err
    assert not (home / ".cursor" / "mcp.json").exists()
