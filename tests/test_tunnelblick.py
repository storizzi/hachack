"""tunnelblick.zsh against a fake Tunnelblick (tests/stubs/osascript): no VPN is touched."""
import json
import os
import shutil
import subprocess
import time

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "tunnelblick.zsh")
STUBS = os.path.join(ROOT, "tests", "stubs")

pytestmark = pytest.mark.skipif(shutil.which("zsh") is None or not os.path.exists("/usr/bin/perl"),
                                reason="needs zsh and /usr/bin/perl")


def run(tmp_path, state, *args, osa_timeout=2, start_grace=3, wall=60):
    (tmp_path / "state.json").write_text(json.dumps(state))
    env = dict(os.environ, PATH=STUBS + os.pathsep + os.environ["PATH"], TB_STUB_DIR=str(tmp_path),
               TUNNELBLICK_OSA_TIMEOUT=str(osa_timeout), TUNNELBLICK_START_GRACE=str(start_grace))
    t0 = time.monotonic()
    p = subprocess.run(["zsh", SCRIPT, *args], capture_output=True, text=True, env=env, timeout=wall)
    p.elapsed = time.monotonic() - t0
    p.state = json.loads((tmp_path / "state.json").read_text())
    return p


def test_connect_waits_through_idle_state_right_after_the_command(tmp_path):
    # Tunnelblick can still say EXITING for a moment after 'connect'
    p = run(tmp_path, {"configs": {"vpn": "EXITING"},
                       "after_connect": {"vpn": ["EXITING", "CONNECTING", "AUTH", "CONNECTED"]}},
            "-t", "20", "connect", "vpn")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "Successfully connected" in p.stdout


def test_connect_that_never_starts_fails_after_the_start_grace(tmp_path):
    p = run(tmp_path, {"configs": {"vpn": "EXITING"}, "after_connect": {"vpn": ["EXITING"]}},
            "-t", "30", "connect", "vpn", start_grace=2)
    assert p.returncode == 5
    assert p.elapsed < 15


def test_connect_that_falls_back_to_idle_fails(tmp_path):
    p = run(tmp_path, {"configs": {"vpn": "EXITING"},
                       "after_connect": {"vpn": ["CONNECTING", "EXITING"]}}, "-t", "20", "connect", "vpn")
    assert p.returncode == 5
    assert "went back to EXITING" in p.stderr


def test_disconnect_waits_until_idle(tmp_path):
    p = run(tmp_path, {"configs": {"vpn": "CONNECTED"},
                       "after_disconnect": {"vpn": ["CONNECTED", "EXITING"]}}, "-t", "20", "disconnect", "vpn")
    assert p.returncode == 0, p.stdout + p.stderr


def test_disconnect_of_a_connection_still_connecting_is_sent(tmp_path):
    # the old script treated anything but CONNECTED/EXITING as 'already disconnected'
    p = run(tmp_path, {"configs": {"vpn": "RECONNECTING"}, "after_disconnect": {"vpn": ["EXITING"]}},
            "-t", "20", "disconnect", "vpn")
    assert p.returncode == 0
    assert ["disconnect", "vpn"] in p.state["calls"]


def test_hanging_disconnect_command_cannot_hang_the_script(tmp_path):
    p = run(tmp_path, {"configs": {"vpn": "CONNECTED"}, "hang": ["disconnect"]},
            "-t", "6", "disconnect", "vpn", osa_timeout=2)
    assert p.returncode == 4
    assert p.elapsed < 20


def test_hanging_state_queries_still_time_out(tmp_path):
    p = run(tmp_path, {"configs": {"vpn": "CONNECTED"}, "hang": ["state"]},
            "-t", "5", "disconnect", "vpn", osa_timeout=2)
    assert p.returncode == 4
    assert p.elapsed < 25


def test_disconnect_with_no_name_disconnects_every_active_connection(tmp_path):
    p = run(tmp_path, {"configs": {"a": "CONNECTED", "b": "EXITING", "c": "CONNECTED"},
                       "after_disconnect": {"a": ["EXITING"], "c": ["EXITING"]}}, "-t", "10", "disconnect")
    assert p.returncode == 0, p.stdout + p.stderr
    sent = [c[1] for c in p.state["calls"] if c[0] == "disconnect"]
    assert sent == ["a", "c"]


def test_names_match_exactly(tmp_path):
    p = run(tmp_path, {"configs": {"work-vpn": "EXITING"}}, "status", "work")
    assert p.returncode == 2


def test_names_with_quotes_reach_tunnelblick_unchanged(tmp_path):
    name = 'Bob\'s "VPN"'
    p = run(tmp_path, {"configs": {name: "CONNECTED"}}, "status", name)
    assert p.returncode == 0
    assert "CONNECTED" in p.stdout


def test_check_reports_unhealthy_dns(tmp_path, monkeypatch):
    monkeypatch.setenv("TB_STUB_DNS_RC", "1")
    p = run(tmp_path, {"configs": {"vpn": "CONNECTED"}}, "check", "vpn")
    assert p.returncode == 6
