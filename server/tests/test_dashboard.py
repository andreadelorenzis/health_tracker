"""Layout della Dashboard salvato sul server."""


def test_layout_roundtrip_and_reset(client):
    assert client.get("/api/dashboard").json() == {"layout": None}          # nessun layout: vale il predefinito
    layout = [{"id": "a1", "type": "run_week"},
              {"id": "a2", "type": "metric", "title": "I miei passi", "size": "wide", "opts": {"metric": "steps", "days": 14}}]
    saved = client.put("/api/dashboard", json={"layout": layout}).json()["layout"]
    assert saved[0] == {"id": "a1", "type": "run_week", "title": None, "size": "normal", "opts": {}}
    assert saved[1]["title"] == "I miei passi" and saved[1]["opts"] == {"metric": "steps", "days": 14}
    assert client.get("/api/dashboard").json()["layout"] == saved
    assert client.put("/api/dashboard", json={"layout": []}).json() == {"layout": []}   # dashboard vuota: è una scelta
    assert client.delete("/api/dashboard").json() == {"layout": None}
    assert client.get("/api/dashboard").json() == {"layout": None}


def test_layout_validation_and_token(client):
    bad = [
        [{"id": "a", "type": "run_week"}, {"id": "a", "type": "run_month"}],        # id duplicati
        [{"id": "a", "type": "<script>"}],
        [{"id": "a", "type": "metric", "size": "enorme"}],
        [{"id": "a", "type": "metric", "opts": {"x": "y" * 700}}],
        [{"id": f"c{i}", "type": "run_week"} for i in range(41)],
    ]
    for layout in bad:
        assert client.put("/api/dashboard", json={"layout": layout}).status_code == 422
    assert client.put("/api/dashboard", json={"layout": []}, headers={"Authorization": ""}).status_code == 401
    assert client.delete("/api/dashboard", headers={"Authorization": ""}).status_code == 401
