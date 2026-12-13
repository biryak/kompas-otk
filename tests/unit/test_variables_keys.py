"""Protocol 49 (lesson 33): variables_set {name, rename} was ok and the name stayed — an unknown key is refused before
anything reaches KOMPAS."""
import pytest

from kompas_mcp.backends.com import ComBackend
from kompas_mcp.errors import Code, KompasMcpError


def test_an_unknown_key_is_refused_before_kompas():
    be = ComBackend.__new__(ComBackend)         # no COM: the refusal comes first
    with pytest.raises(KompasMcpError) as e:
        be.variables_set("doc:1", [{"name": "aa", "value": 1}, {"name": "aa", "rename": "bb"}])
    assert e.value.code == Code.VALIDATION and "items[1]" in e.value.message and "rename" in e.value.message
