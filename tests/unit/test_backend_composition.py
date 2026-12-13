"""ComBackend is assembled from one mixin per subject. No name may be defined in two of them: the method resolution
order would then silently pick one, and moving a method between modules could change behaviour."""

import collections

import pytest


def test_no_member_is_defined_in_two_mixins():
    com = pytest.importorskip("kompas_mcp.backends.com", reason="needs pywin32 and a KOMPAS installation",
                              exc_type=ImportError)
    mixins = com.ComBackend.__mro__[1:-1]
    seen = collections.Counter(n for c in mixins for n in vars(c) if not n.startswith("__"))
    assert not [n for n, k in seen.items() if k > 1]
    # public methods are the worker's RPC surface: helpers must start with an underscore
    assert callable(com.ComBackend.inspect_model) and callable(com.ComBackend.drw_add_dimension)
