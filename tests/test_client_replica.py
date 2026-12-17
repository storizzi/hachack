import base64
import re

import pytest

from hac_client import HACClient
from read_replica import WRAPPER_MARKER


class FakeResponse:
    status_code = 200
    headers = {}
    text = "{}"

    def json(self):
        return {"executionResult": "OK", "outputText": "REPLICA=readonly", "stacktraceText": ""}


class RecordingSession:
    def __init__(self):
        self.posts = []

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        self.posts.append({"url": url, "data": data})
        return FakeResponse()


@pytest.fixture
def client():
    c = HACClient("https://hac.example/hac", "user", "pass")
    c.session = RecordingSession()
    c.csrf_token = "token"
    c.is_authenticated = lambda: True
    return c


def test_plain_script_is_sent_as_is(client):
    result = client.execute_groovy_script("println 1")
    sent = client.session.posts[0]["data"]
    assert sent["script"] == "println 1"
    assert sent["commit"] == "false"
    assert result["executionResult"] == "OK"


def test_replica_sends_the_wrapper(client):
    client.execute_groovy_script("println 'x'", replica=True)
    sent = client.session.posts[0]["data"]
    assert sent["script"].startswith(WRAPPER_MARKER)
    assert sent["commit"] == "false"
    encoded = re.search(r"decode\('([A-Za-z0-9+/=]*)'\)", sent["script"]).group(1)
    assert base64.b64decode(encoded).decode("utf-8") == "println 'x'"


def test_replica_with_commit_is_refused_before_any_request(client):
    with pytest.raises(ValueError):
        client.execute_groovy_script("println 1", commit=True, replica=True)
    assert client.session.posts == []
