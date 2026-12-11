import json
import time

import pytest
from fastapi.testclient import TestClient

from santa import settings
from santa.web.app import create_app
from santa.web.demo import make_demo_start_fn
from santa.web.runner import RunRegistry

JSON = {"content-type": "application/json"}
SID_A = "a" * 24
SID_B = "b" * 24


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("santa.web.runner.KEEPALIVE_S", 0.2)  # abandoned streams notice a closed client quickly
    config = settings.load_config()
    registry = RunRegistry(make_demo_start_fn(speed=0))
    with TestClient(create_app(registry, config, demo=True), headers={"X-Session-Id": SID_A}) as c:
        yield c


def read_events(client, after=0, until=("waiting", "end")):
    """Read the SSE stream until one of the `until` event types arrives."""
    events = []
    with client.stream("GET", f"/api/events?after={after}") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
                if events[-1]["type"] in until:
                    break
    return events


def wait_until(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not reached")


def test_index_and_static_are_served(client):
    page = client.get("/")
    assert page.status_code == 200 and 'lang="fr"' in page.text and 'data-lang="en"' in page.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/i18n.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_config_endpoint_exposes_models_not_secrets(client):
    data = client.get("/api/config").json()
    assert data["demo"] is True
    assert set(data["agents"]) == {"santa", "profiler", "trend", "grinch"}
    assert "key" not in json.dumps(data).lower()


def test_full_demo_conversation_over_http(client):
    assert client.post("/api/start", headers=JSON).status_code == 200
    answers = iter(["oui", "ma mère", "elle aime la cuisine"])

    seen: list[dict] = []
    cursor = 0
    while True:
        events = read_events(client, after=cursor)
        seen += events
        cursor += len(events)
        if events[-1]["type"] == "end":
            break
        assert events[-1]["type"] == "waiting"
        assert client.post("/api/answer", json={"text": next(answers)}).status_code == 200

    kinds = [e["type"] for e in seen]
    assert kinds[-1] == "end" and seen[-1]["finished"] is True
    assert {"delegate", "reply", "tool", "profile", "final", "waiting", "progress", "verdict"} <= set(kinds)
    assert [e["text"] for e in seen if e["type"] == "user_message"] == ["oui", "ma mère", "elle aime la cuisine"]
    final = next(e for e in seen if e["type"] == "final")
    assert "FIN_DE_RUN" not in final["markdown"] and "3 idées" in final["markdown"]
    # a reload replays the same run
    assert read_events(client, until=("end",))[-1]["type"] == "end"


def run_to_final(client, lang):
    assert client.post("/api/start", json={"lang": lang}).status_code == 200
    seen, cursor = [], 0
    while True:
        events = read_events(client, after=cursor)
        seen += events
        cursor += len(events)
        if events[-1]["type"] == "end":
            return seen
        assert client.post("/api/answer", json={"text": "ok"}).status_code == 200


def test_demo_follows_the_requested_language(client):
    final = next(e for e in run_to_final(client, "en") if e["type"] == "final")
    assert "3 ideas" in final["markdown"] and "idées" not in final["markdown"]
    assert client.post("/api/start", json={"lang": "de"}).status_code == 422


def test_sessions_are_isolated(client):
    other = TestClient(client.app, headers={"X-Session-Id": SID_B})
    assert client.post("/api/start", json={"lang": "fr"}).status_code == 200
    wait_until(lambda: client.get("/api/state").json()["events"] > 0)
    # the other browser sees nothing of it, cannot answer into it, and starts its own run
    assert other.get("/api/state").json()["events"] == 0
    assert other.post("/api/answer", json={"text": "intrus"}).status_code == 409
    assert other.post("/api/stop", headers=JSON).json() == {"ok": False}
    assert other.post("/api/start", json={"lang": "en"}).status_code == 200
    mine = read_events(client, until=("waiting",))
    theirs = read_events(other, until=("waiting",))
    speaks = lambda evs: " ".join(e["text"] for e in evs if e["type"] == "speak")
    assert "Père Noël" in speaks(mine) and "Santa" in speaks(theirs)
    assert all(e["type"] != "user_message" or e["text"] != "intrus" for e in mine + theirs)


def test_session_id_is_required():
    from fastapi.testclient import TestClient as TC
    config = settings.load_config()
    bare = TC(create_app(RunRegistry(make_demo_start_fn(speed=0)), config, demo=True))
    assert bare.get("/api/state").status_code == 400
    assert bare.get("/api/state", headers={"X-Session-Id": "../etc"}).status_code == 400
    assert bare.get("/api/state?sid=" + "c" * 16).status_code == 200


def test_too_many_concurrent_runs_are_refused(monkeypatch):
    config = settings.load_config()
    registry = RunRegistry(make_demo_start_fn(speed=0), max_running=1)
    app = create_app(registry, config, demo=True)
    a = TestClient(app, headers={"X-Session-Id": SID_A})
    b = TestClient(app, headers={"X-Session-Id": SID_B})
    assert a.post("/api/start", json={}).status_code == 200
    assert b.post("/api/start", json={}).status_code == 429
    a.post("/api/stop", headers=JSON)


def test_cannot_start_twice_nor_answer_when_idle(client):
    assert client.post("/api/answer", json={"text": "salut"}).status_code == 409
    assert client.post("/api/start", headers=JSON).status_code == 200
    assert client.post("/api/start", headers=JSON).status_code == 409


def test_stop_ends_the_run(client):
    client.post("/api/start", headers=JSON)
    wait_until(lambda: client.get("/api/state").json()["events"] > 0)
    assert client.post("/api/stop", headers=JSON).json() == {"ok": True}
    events = read_events(client, until=("end",))
    assert events[-1]["type"] == "end" and events[-1]["finished"] is False


def test_guards(client):
    assert client.post("/api/start", content="x", headers={"content-type": "text/plain"}).status_code == 415
    assert client.post("/api/answer", json={"text": ""}).status_code == 422
    assert client.post("/api/answer", json={"text": "x" * 5000}).status_code == 422
    assert client.get("/api/state", headers={"host": "evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"host": "localhost:8765"}).status_code == 200
    assert "default-src 'self'" in client.get("/api/state").headers["content-security-policy"]
