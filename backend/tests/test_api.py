import json

from fastapi.testclient import TestClient

from panchayat.services.app import create_app


def test_session_lifecycle_over_http(settings, service):
    app = create_app(settings, service)
    with TestClient(app) as client:
        r = client.post("/v1/sessions", json={"question": "What if Pune introduced a 4-day workweek?",
                                              "visibility": "public"})
        assert r.status_code == 202
        sid = r.json()["sid"]

        events = []
        with client.stream("GET", f"/v1/sessions/{sid}/events") as stream:
            for line in stream.iter_lines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:]))
        assert events[-1]["payload"]["status"] == "completed"
        assert any(e["type"] == "report.completed" for e in events)

        # Resume mid-stream with Last-Event-ID: only later events come back.
        with client.stream("GET", f"/v1/sessions/{sid}/events", headers={"Last-Event-ID": "10"}) as stream:
            seqs = [json.loads(l[5:])["seq"] for l in stream.iter_lines() if l.startswith("data:")]
        assert seqs[0] == 11

        cards = client.get("/v1/agents").json()
        assert len(cards) == 23
        assert client.get("/a2a/ethicist/.well-known/agent-card.json").json()["name"] == "Ethicist"
        assert client.post(f"/v1/sessions/{sid}/interjections", json={"text": "too late"}).status_code == 404
