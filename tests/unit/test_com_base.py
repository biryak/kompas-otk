"""backends/com_base helpers that need no KOMPAS."""


def test_try_cast_of_none_is_none():
    # a document KOMPAS lists but cannot give (Documents.Item -> None after a doc_open stuck past its timeout):
    # reset_global_state on attach answered INTERNAL «'NoneType' object has no attribute 'QueryInterface'»
    from kompas_mcp.backends.com_base import try_cast
    assert try_cast(None, "IKompasDocument3D") is None
