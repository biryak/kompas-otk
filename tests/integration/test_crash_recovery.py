"""Live: a crashed worker leaves global KOMPAS state dirty (spike s06); the supervisor must reset it on
restart before serving the next call. KOMPAS itself is never touched by the kill."""

import asyncio
import os
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.kompas,
              pytest.mark.skipif(os.environ.get("KOMPAS_INTEGRATION") != "1", reason="KOMPAS_INTEGRATION!=1")]

SPIKES = Path(__file__).resolve().parents[2] / "spikes"


def test_global_state_reset_after_worker_crash():
    sys.path.insert(0, str(SPIKES))
    import _live as L  # noqa: E402

    from kompas_mcp.errors import KompasMcpError
    from kompas_mcp.supervisor import Supervisor

    app = L.attach()
    pid_before = L.app_pid(app)

    async def go():
        sup = Supervisor(backend="com")
        try:
            await sup.call("status")
            gen0 = sup.gen
            app.HideMessage = L.ksHideMessageNo      # what a worker killed mid-export leaves behind
            sup._proc.kill()                          # simulated crash of OUR worker process
            await sup._proc.wait()
            with pytest.raises(KompasMcpError):       # the in-flight call learns about the crash
                await sup._roundtrip("status", {}, 10)
            st = await sup.call("status")             # restart -> reset_global_state -> status
            return gen0, sup.gen, st
        finally:
            await sup.close()

    gen0, gen1, st = asyncio.run(go())
    assert gen1 > gen0                                # old handles are now STALE_REF
    assert app.HideMessage == L.ksShowMessage         # leaked state was reset
    assert st["hide_message"] == 0
    assert L.app_pid(app) == pid_before               # KOMPAS process untouched
