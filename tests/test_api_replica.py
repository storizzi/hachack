import pytest

fastapi = pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

import hac_api  # noqa: E402


class FakeHAC:
    def __init__(self):
        self.calls = []

    def is_authenticated(self):
        return True

    def execute_groovy_script(self, script, commit=False, replica=False):
        self.calls.append({"script": script, "commit": commit, "replica": replica})
        return {"executionResult": "OK", "outputText": "", "stacktraceText": ""}


@pytest.fixture
def fake(monkeypatch):
    f = FakeHAC()
    monkeypatch.setattr(hac_api, "get_hac_client", lambda *a, **k: f)
    return f


BODY = {"hac_url": "https://hac.example/hac", "username": "u", "password": "p", "script": "println 1"}


def test_replica_defaults_to_false(fake):
    r = TestClient(hac_api.app).post("/execute_groovy", json=BODY)
    assert r.status_code == 200
    assert fake.calls[0]["replica"] is False


def test_replica_is_passed_through(fake):
    r = TestClient(hac_api.app).post("/execute_groovy", json={**BODY, "replica": True})
    assert r.status_code == 200
    assert fake.calls[0] == {"script": "println 1", "commit": False, "replica": True}
