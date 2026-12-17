"""VPN operations in hac_api, with the VPN script replaced by stand-ins."""
import asyncio
import textwrap

import pytest

pytest.importorskip("fastapi")
import hac_api  # noqa: E402


class FakeVPN:
    def __init__(self, state="off"):
        self.state = state
        self.cmds = []

    async def run(self, cmd, connection, timeout=None):
        self.cmds.append((cmd, timeout))
        self.state = {"connect": "on", "disconnect": "off"}.get(cmd, self.state)
        return ""

    async def status(self, connection):
        return self.state

    async def check(self, connection):
        return 0 if self.state == "on" else 7


@pytest.fixture
def vpn(monkeypatch):
    f = FakeVPN()
    monkeypatch.setattr(hac_api, "_run_vpn_cmd", f.run)
    monkeypatch.setattr(hac_api, "_get_status", f.status)
    monkeypatch.setattr(hac_api, "_vpn_check", f.check)
    hac_api.vpn_operations.clear()
    hac_api.active_vpn_tasks.clear()
    return f


def start_on(vpn, revert):
    hac_api.vpn_operations["v"] = {"operation_id": "op1", "connection": "v", "status": "pending",
                                   "started_at": 0, "step_started_at": 0}
    task = asyncio.ensure_future(hac_api._vpn_on_task("v", "op1", revert))
    hac_api.active_vpn_tasks["v"] = task
    return task


def test_on_stays_on_until_the_revert_timeout(vpn):
    async def go():
        task = start_on(vpn, revert=1.0)
        await asyncio.sleep(0.4)
        assert vpn.state == "on", "turned off before the revert timeout"
        assert hac_api.vpn_operations["v"]["status"] == "completed"
        assert not task.done()
        await asyncio.wait_for(task, 5)
        assert vpn.state == "off"
        assert [c for c, _ in vpn.cmds] == ["connect", "disconnect"]
    asyncio.run(go())


def test_on_without_revert_stays_on(vpn):
    async def go():
        await asyncio.wait_for(start_on(vpn, revert=0), 5)
        assert vpn.state == "on"
        assert hac_api.vpn_operations["v"]["status"] == "completed"
    asyncio.run(go())


def test_a_newer_operation_stops_the_pending_revert(vpn):
    async def go():
        task = start_on(vpn, revert=1.0)
        await asyncio.sleep(0.3)
        hac_api.vpn_operations["v"] = {"operation_id": "op2", "status": "completed"}
        await asyncio.wait_for(task, 5)
        assert vpn.state == "on"
    asyncio.run(go())


def test_off_passes_the_step_timeout_to_the_script(vpn, monkeypatch):
    vpn.state = "on"
    hac_api.vpn_operations["v"] = {"operation_id": "op1", "status": "pending", "retry_steps": [7],
                                   "started_at": 0, "step_started_at": 0}
    asyncio.run(hac_api._vpn_off_task_inner("v"))
    assert vpn.cmds == [("disconnect", 7)]
    assert hac_api.vpn_operations["v"]["status"] == "completed"


def test_a_hanging_script_is_stopped(tmp_path, monkeypatch):
    script = tmp_path / "vpn.sh"
    script.write_text("#!/bin/sh\nsleep 600\n")
    script.chmod(0o755)
    monkeypatch.setattr(hac_api, "VPN_SCRIPT_PATH", str(script))
    monkeypatch.setattr(hac_api, "VPN_SCRIPT_GRACE", 0)

    async def go():
        with pytest.raises(hac_api.HTTPException) as e:
            await hac_api._run_vpn_cmd("disconnect", "v", timeout=1)
        assert e.value.status_code == 504
    asyncio.run(asyncio.wait_for(go(), 15))


@pytest.mark.parametrize("state,expected", [("CONNECTED", "on"), ("EXITING", "off"),
                                            ("DISCONNECTED", "off"), ("RECONNECTING", "changing")])
def test_status_mapping(tmp_path, monkeypatch, state, expected):
    script = tmp_path / "vpn.sh"
    script.write_text(textwrap.dedent(f"""\
        #!/bin/sh
        echo "Status of 'v': {state}"
        """))
    script.chmod(0o755)
    monkeypatch.setattr(hac_api, "VPN_SCRIPT_PATH", str(script))
    assert asyncio.run(hac_api._get_status("v")) == expected


def test_put_on_reverts_after_its_timeout_and_timeout_0_stays_on(vpn):
    # through the endpoint: before 0.2.0 the ON operation cancelled itself and never reverted
    async def go(timeout):
        hac_api.vpn_operations.clear(); hac_api.active_vpn_tasks.clear(); vpn.state = "off"; vpn.cmds.clear()
        await hac_api.vpn_control(connection="v", action="on", timeout=timeout)
        await asyncio.sleep(0.3)
        assert vpn.state == "on"
        await asyncio.sleep(1.2)
        return vpn.state
    assert asyncio.run(go(1)) == "off"
    assert asyncio.run(go(0)) == "on"
