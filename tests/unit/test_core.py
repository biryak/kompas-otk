import json
import os
from pathlib import Path

import pytest

from kompas_mcp.errors import Code, KompasMcpError
from kompas_mcp.handles import DocRef, ObjRef, parse_doc, parse_obj, parse_topo
from kompas_mcp.policy import Policy, check_path, load_policy

KID = '{"version":"419430479","type":"2","data":{"type":"238","embodiment":"","component":"","name":"11 | "}}'


# ------------------------------------------------------------------ handles
def test_doc_roundtrip():
    d = DocRef(3, "0a1b2c3d")
    assert parse_doc(str(d), 3) == d


def test_stale_generation():
    with pytest.raises(KompasMcpError) as e:
        parse_doc("doc:2:0a1b2c3d", 3)
    assert e.value.code is Code.STALE_REF


@pytest.mark.parametrize("bad", ["", "doc:x:0a1b2c3d", "doc:1:ZZZZZZZZ", "obj:1:0a1b2c3d:", "doc:1:0a1b2c3d "])
def test_malformed(bad):
    with pytest.raises(KompasMcpError) as e:
        parse_doc(bad, 1) if bad.startswith("doc") or not bad else parse_obj(bad, 1)
    assert e.value.code is Code.VALIDATION


def test_obj_roundtrip_and_empty_id_rejected():
    o = ObjRef(DocRef(1, "0a1b2c3d"), KID)
    assert parse_obj(str(o), 1).kompas_id == KID
    import base64
    empty = base64.urlsafe_b64encode(b"").decode() or "AA=="
    with pytest.raises(KompasMcpError):
        parse_obj(f"obj:1:0a1b2c3d:{empty}", 1)


def test_topo_revision():
    assert parse_topo("topo:1:0a1b2c3d:r5:2", 1, 5).n == 2
    with pytest.raises(KompasMcpError) as e:
        parse_topo("topo:1:0a1b2c3d:r4:2", 1, 5)
    assert e.value.code is Code.STALE_REF


# ------------------------------------------------------------------ policy
def no_hklm():
    return None


def trusted(_):
    return True, ""


def untrusted(_):
    return False, "owner is user"


def test_unmanaged_cannot_enable_power_or_python(tmp_path):
    p = load_policy(env={"KOMPAS_MCP_PROFILE": "power", "KOMPAS_MCP_ALLOW_PYTHON": "1"},
                    hklm_reader=no_hklm, policy_file=tmp_path / "none.json")
    assert p.status == "unmanaged"
    assert p.profile == "standard"
    assert not p.allow_python


def test_untrusted_file_is_ignored(tmp_path):
    f = tmp_path / "policy.json"
    f.write_text(json.dumps({"profile": "power", "allow_python": True}), encoding="utf-8")
    p = load_policy(env={}, hklm_reader=no_hklm, policy_file=f, acl_checker=untrusted)
    assert p.status == "untrusted"
    assert not p.allow_python and p.profile == "standard"


def test_trusted_file_enables_power_and_env_only_narrows(tmp_path):
    f = tmp_path / "policy.json"
    f.write_text(json.dumps({"profile": "power", "allow_python": True, "roots": [str(tmp_path)]}),
                 encoding="utf-8")
    p = load_policy(env={}, hklm_reader=no_hklm, policy_file=f, acl_checker=trusted)
    assert p.managed and p.profile == "power" and p.allow_python
    outside = str(Path(tmp_path).parent / "elsewhere")
    p2 = load_policy(env={"KOMPAS_MCP_PROFILE": "read-only",
                          "KOMPAS_MCP_ROOTS": os.pathsep.join([str(tmp_path / "sub"), outside])},
                     hklm_reader=no_hklm, policy_file=f, acl_checker=trusted)
    assert p2.profile == "read-only" and not p2.allow_python
    assert p2.roots == (str(tmp_path / "sub"),)


def test_hklm_wins_and_enterprise_overlay(tmp_path):
    p = load_policy(env={}, hklm_reader=lambda: {"profile": "power", "allow_python": 1, "enterprise": 1},
                    policy_file=tmp_path / "x.json")
    assert p.source.startswith("HKLM")
    assert p.enterprise and p.redact and not p.allow_screenshot and p.require_human_confirm
    assert p.profile == "standard" and not p.allow_python


# ------------------------------------------------------------------ paths
@pytest.fixture
def pol(tmp_path):
    (tmp_path / "pdm").mkdir()
    return Policy(roots=(str(tmp_path),), managed_pdm_dirs=(str(tmp_path / "pdm"),))


def test_path_inside_root(pol, tmp_path):
    assert check_path(str(tmp_path / "a.m3d"), pol, write=True).name == "a.m3d"


@pytest.mark.parametrize("suffix", ["..\\x.m3d", "a.m3d:stream", "con", "a.m3d.", "a.m3d "])
def test_path_tricks_denied(pol, tmp_path, suffix):
    with pytest.raises(KompasMcpError) as e:
        check_path(str(tmp_path) + "\\" + suffix, pol, write=True)
    assert e.value.code is Code.PATH_DENIED


def test_path_outside_root_and_relative(pol, tmp_path):
    for bad in ["relative\\a.m3d", "C:\\Windows\\a.m3d", "\\\\?\\C:\\a.m3d", "\\\\.\\PhysicalDrive0"]:
        with pytest.raises(KompasMcpError):
            check_path(bad, pol, write=False)


def test_pdm_dir_and_readonly_file(pol, tmp_path):
    with pytest.raises(KompasMcpError) as e:
        check_path(str(tmp_path / "pdm" / "x.cdw"), pol, write=True)
    assert e.value.code is Code.READ_ONLY_MANAGED
    assert check_path(str(tmp_path / "pdm" / "x.cdw"), pol, write=False)
    ro = tmp_path / "ro.m3d"
    ro.write_bytes(b"x")
    os.chmod(ro, 0o444)
    try:
        with pytest.raises(KompasMcpError) as e:
            check_path(str(ro), pol, write=True)
        assert e.value.code is Code.READ_ONLY_MANAGED
    finally:
        os.chmod(ro, 0o666)


def test_junction_escape_denied(pol, tmp_path):
    import subprocess
    target = tmp_path.parent / (tmp_path.name + "_outside")
    target.mkdir(exist_ok=True)
    link = tmp_path / "jn"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("cannot create junction")
    with pytest.raises(KompasMcpError) as e:
        check_path(str(link / "evil.m3d"), pol, write=True)
    assert e.value.code is Code.PATH_DENIED


def test_no_roots_configured(tmp_path):
    with pytest.raises(KompasMcpError):
        check_path(str(tmp_path / "a.m3d"), Policy(), write=False)


def _elevated() -> bool:
    import ctypes
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def test_real_acl_checker(tmp_path):
    from kompas_mcp.policy import _acl_is_trusted
    f = tmp_path / "policy.json"
    f.write_text("{}", encoding="utf-8")
    ok, why = _acl_is_trusted(f)
    if not _elevated():  # CI runners are elevated: their files are owned by Administrators (trusted by design)
        assert not ok and "owner" in why  # created by the current (non-admin) user
    ok_sys, why_sys = _acl_is_trusted(Path(os.environ["SystemRoot"]) / "System32" / "drivers" / "etc")
    assert ok_sys, why_sys
