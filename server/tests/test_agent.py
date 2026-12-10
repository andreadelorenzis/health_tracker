"""Agent loop with a fake provider: no network, hand-written turns."""
import json

import pytest

from app import config
from app.agent import registry, sql_guard
from app.agent.types import ToolCall, Turn
from app.food import llm

from .factories import make_run
from .test_food import fake_item

# meal tools are commented out (meals moved to LibreMeal): their tests stay for when they come back
MEALS_IN_LIBREMEAL = pytest.mark.skip(reason="meal tools not registered: meals are in LibreMeal")


class FakeProvider:
    """Returns the turns in order and records what it received."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    def complete(self, system, messages, tools, schema=None):
        self.calls.append({"system": system, "messages": list(messages), "tools": [t.name for t in tools]})
        return self.turns.pop(0) if self.turns else Turn(text="fine")


def call(tool_name, /, **args):
    return Turn(tool_calls=[ToolCall(id=f"c-{tool_name}", name=tool_name, args=args)])


@pytest.fixture()
def agent(client, tmp_path, monkeypatch):
    """Configures two fake models and returns a function to set the turns."""
    models = [
        {"id": "fake", "label": "Fake", "provider": "fake", "model": "x"},
        {"id": "small", "label": "Small", "provider": "fake", "model": "y", "allow_write": False,
         "tool_set": "simple"},
    ]
    path = tmp_path / "agent_models.json"
    path.write_text(json.dumps(models))
    monkeypatch.setattr(config, "AGENT_MODELS_FILE", path)
    state = {}
    monkeypatch.setitem(registry.PROVIDERS, "fake", lambda entry, key: state["provider"])
    registry._cache.clear()

    def script(*turns):
        registry._cache.clear()
        state["provider"] = FakeProvider(turns)
        return state["provider"]
    return script


def events(resp):
    assert resp.status_code == 200, resp.text
    return [json.loads(line) for line in resp.text.splitlines()]


def chat(client, message, model_id="fake", conversation_id=None):
    return events(client.post("/api/agent/chat", json={"message": message, "model_id": model_id,
                                                       "conversation_id": conversation_id}))


def add_run(client, **kw):
    client.post("/api/ingest/runs", json={"runs": [make_run(**kw)]})
    return client.get("/api/activities").json()["activities"][0]["id"]


# ---------- read ----------

def test_read_tool_then_answer(client, agent):
    add_run(client)
    p = agent(call("list_activities", start="2026-11-01"), Turn(text="Hai fatto 1 corsa da 5 km."))
    ev = chat(client, "quante corse ho fatto?")
    types_ = [e["type"] for e in ev]
    assert types_[0] == "start" and types_[-1] == "done"
    assert {"type": "text", "text": "Hai fatto 1 corsa da 5 km."} in ev
    tool_msg = p.calls[1]["messages"][-1]
    assert tool_msg.role == "tool" and tool_msg.result["count"] == 1
    assert tool_msg.result["activities"][0]["distance_m"] == 5000
    assert "Oggi è" in p.calls[0]["system"]

    # the conversation is saved and continues
    conv_id = ev[0]["conversation_id"]
    p2 = agent(Turn(text="ok"))
    chat(client, "e poi?", conversation_id=conv_id)
    assert [m.role for m in p2.calls[0]["messages"]] == ["user", "assistant", "tool", "assistant", "user"]
    conv = client.get(f"/api/agent/conversations/{conv_id}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant", "assistant", "user", "assistant"]


def test_invalid_args_and_unknown_tool_go_back_to_model(client, agent):
    p = agent(Turn(tool_calls=[ToolCall(id="a", name="list_activities", args={"limit": 99999}),
                               ToolCall(id="b", name="drop_everything", args={})]),
              Turn(text="scusa"))
    ev = chat(client, "dammi tutto")
    results = [m.result for m in p.calls[1]["messages"] if m.role == "tool"]
    assert "Argomenti non validi" in results[0]["error"]
    assert "inesistente" in results[1]["error"]
    assert ev[-1]["type"] == "done"


def test_broken_arguments_from_provider_go_back_to_model(client, agent):
    bad = ToolCall(id="a", name="list_activities", args={}, meta={"args_error": "Argomenti non in JSON valido: {"})
    p = agent(Turn(tool_calls=[bad]), Turn(text="riprovo"))
    chat(client, "dammi le corse")
    assert "JSON valido" in p.calls[1]["messages"][-1].result["error"]


def test_small_model_gets_no_sql_and_no_writes(client, agent):
    p = agent(call("query_sql", sql="SELECT 1"), Turn(text="ok"))
    chat(client, "ciao", model_id="small")
    tools = p.calls[0]["tools"]
    assert "list_activities" in tools
    assert "query_sql" not in tools and "delete_activity" not in tools and "log_meal" not in tools
    assert "non permesso" in p.calls[1]["messages"][-1].result["error"]


def test_models_endpoint_hides_keys_and_needs_token(client, agent, monkeypatch):
    monkeypatch.setenv("SECRET_ENV", "sk-segreto")
    r = client.get("/api/agent/models")
    assert r.status_code == 200
    assert r.json()["default"] == "fake"
    assert "sk-" not in r.text
    assert client.get("/api/agent/models", headers={"Authorization": ""}).status_code == 401
    assert client.post("/api/agent/chat", json={"message": "x"}, headers={"Authorization": ""}).status_code == 401


def test_provider_error_becomes_event(client, agent, monkeypatch):
    monkeypatch.setitem(registry.PROVIDERS, "fake", lambda e, k: (_ for _ in ()).throw(registry.ProviderError("quota")))
    registry._cache.clear()
    ev = chat(client, "ciao")
    assert ev[-1] == {"type": "error", "detail": "quota"}


# ---------- read-only SQL ----------

def test_query_sql_reads(client, agent):
    add_run(client)
    p = agent(call("query_sql", sql="WITH x AS (SELECT distance_m FROM run) SELECT count(*) AS n, "
                                    "sum(distance_m) AS d FROM x"), Turn(text="ok"))
    chat(client, "quanti km?")
    res = p.calls[1]["messages"][-1].result
    assert res["columns"] == ["n", "d"] and res["rows"] == [[1, 5000.0]]


@pytest.mark.parametrize("sql", [
    "DELETE FROM run",
    "UPDATE run SET title='x'",
    "INSERT INTO meal(eaten_at, raw_text, source, created_at) VALUES ('2026-01-01', '', 'x', '2026-01-01')",
    "DROP TABLE run",
    "SELECT 1; DELETE FROM run",
    "ATTACH DATABASE 'x.db' AS x",
    "PRAGMA writable_schema=ON",
    "SELECT load_extension('x')",
    "WITH d AS (DELETE FROM run RETURNING id) SELECT * FROM d",
    "SELECT * FROM agentaction",
    "VACUUM",
])
def test_query_sql_rejects_writes(client, sql):
    add_run(client)
    with pytest.raises(sql_guard.SqlRejected):
        sql_guard.run_select(sql)
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_query_sql_row_limit(client):
    res = sql_guard.run_select("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n LIMIT 500) "
                               "SELECT i FROM n")
    assert res["row_count"] == 200 and res["truncated"] is True


def test_query_sql_timeout(client, monkeypatch):
    monkeypatch.setattr(sql_guard, "TIMEOUT_S", 0.2)
    with pytest.raises(sql_guard.SqlRejected, match="interrotta"):
        sql_guard.run_select("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) "
                             "SELECT count(*) FROM n")


# ---------- writes with confirmation ----------

def confirm(client, conv_id, action_id, approve=True):
    return events(client.post("/api/agent/confirm", json={"conversation_id": conv_id, "action_id": action_id,
                                                          "approve": approve}))


def test_write_needs_confirmation_then_undo(client, agent):
    run_id = add_run(client)
    p = agent(call("delete_activity", activity_id=run_id))
    ev = chat(client, "elimina la corsa")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert pending["status"] == "pending" and "Elimina l'attività" in pending["title"]
    assert ev[-1]["awaiting"] == [pending["id"]]
    assert len(client.get("/api/activities").json()["activities"]) == 1      # nothing changed
    assert len(p.calls) == 1                                                # the loop stopped

    p.turns.append(Turn(text="Eliminata."))
    ev2 = confirm(client, ev[0]["conversation_id"], pending["id"])
    action = next(e for e in ev2 if e["type"] == "action")["action"]
    assert action["status"] == "approved" and action["can_undo"]
    assert {"type": "text", "text": "Eliminata."} in ev2
    assert client.get("/api/activities").json()["activities"] == []
    assert p.calls[1]["messages"][-1].result == {"deleted": run_id}

    # a second confirmation does not re-run
    assert confirm(client, ev[0]["conversation_id"], pending["id"])[-1]["type"] == "error"

    undone = client.post(f"/api/agent/actions/{pending['id']}/undo").json()
    assert undone["status"] == "undone"
    acts = client.get("/api/activities").json()["activities"]
    assert len(acts) == 1 and acts[0]["distance_m"] == 5000
    detail = client.get(f"/api/runs/{acts[0]['id']}").json()
    assert detail["hr"] and detail["route"] and detail["best_efforts"]
    # the source was restored: a new sync of the same run does not duplicate it
    client.post("/api/ingest/runs", json={"runs": [make_run()]})
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_reject_leaves_db_untouched(client, agent):
    run_id = add_run(client)
    p = agent(call("update_activity", activity_id=run_id, exercise_type="walking"), Turn(text="Va bene"))
    ev = chat(client, "era una camminata")
    action_id = next(e for e in ev if e["type"] == "pending")["action"]["id"]
    ev2 = confirm(client, ev[0]["conversation_id"], action_id, approve=False)
    assert next(e for e in ev2 if e["type"] == "action")["action"]["status"] == "rejected"
    assert client.get("/api/activities").json()["activities"][0]["exercise_type"] == "running"
    assert "rifiutato" in p.calls[1]["messages"][-1].result["error"]


def test_new_message_rejects_pending(client, agent):
    run_id = add_run(client)
    agent(call("delete_activity", activity_id=run_id))
    ev = chat(client, "elimina")
    conv_id = ev[0]["conversation_id"]
    p = agent(Turn(text="ok, niente"))
    chat(client, "no aspetta", conversation_id=conv_id)
    roles = [m.role for m in p.calls[0]["messages"]]
    assert roles == ["user", "assistant", "tool", "user"]                   # the call has its response
    assert client.get("/api/agent/actions").json()["actions"][0]["status"] == "rejected"
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_preview_error_goes_to_model_without_pending(client, agent):
    p = agent(call("delete_activity", activity_id=999), Turn(text="non esiste"))
    ev = chat(client, "elimina l'attività")
    assert not any(e["type"] == "pending" for e in ev)
    assert "non trovata" in p.calls[1]["messages"][-1].result["error"]


BANANA = {"ref_id": "123", "name": "Banana", "amount": 1, "unit": "pz", "amount_g": 118, "estimated_amount": True}


@MEALS_IN_LIBREMEAL
def test_analyze_then_log_meal(client, agent, monkeypatch):
    """analyze_meal_text writes nothing; log_meal receives its items and the server takes the values."""
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr("app.food.db_ready", lambda: True)
    calls = []

    def fake_analyze(text, emit):
        calls.append(text)
        return [fake_item()]
    monkeypatch.setattr(llm, "analyze_meal", fake_analyze)

    p = agent(call("analyze_meal_text", text="una banana"),
              call("log_meal", items=[{**BANANA, "brand": "x", "kcal": 1}], meal_type="spuntino pomeriggio", eaten_at="2026-11-10T16:00"))
    ev = chat(client, "ho mangiato una banana alle 16")
    analysis = p.calls[1]["messages"][-1].result
    assert analysis["items"][0]["ref_id"] == "123" and analysis["kcal"] == 105 and not analysis["items"][0]["ai_estimate"]
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert any("Banana" in d for d in pending["details"]) and "105 kcal" in pending["title"]
    assert client.get("/api/meals").json()["meals"] == []

    confirm(client, ev[0]["conversation_id"], pending["id"])
    assert calls == ["una banana"]                                           # no second analysis
    meal = client.get("/api/meals").json()["meals"][0]
    assert meal["meal_type"] == "spuntino pomeriggio" and meal["source"] == "assistant" and meal["raw_text"] == "Banana 1 pz"
    assert meal["local_time"].startswith("2026-11-10T16:00")
    assert meal["totals"]["calories"] == pytest.approx(105, abs=0.1)

    client.post(f"/api/agent/actions/{pending['id']}/undo")
    assert client.get("/api/meals").json()["meals"] == []


@MEALS_IN_LIBREMEAL
def test_meal_tools_take_search_results_without_analysis(client, agent, monkeypatch):
    """items chosen with search_food; the values come from the original row, not from the model's."""
    from app.food import lookup, search
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr("app.food.db_ready", lambda: True)
    monkeypatch.setattr(llm, "analyze_meal", lambda *a: pytest.fail("non deve analizzare"))
    row = {"id": "8001234", "source": "db", "kind": "food", "name": "Yogurt greco proteico", "brand": "Marca",
           "calories_100g": 60.0, "protein_100g": 10.0, "carbs_100g": 4.0, "fat_100g": 0.2, "fiber_100g": 0.0}
    searched = []
    monkeypatch.setattr(search, "search_foods", lambda q, top_k=5: (searched.append(q), ([row], []))[1])
    lookup._rows.clear()
    oil = client.get("/api/food/catalog").json()["items"][0]

    items = [{"ref_id": "8001234", "name": "Yogurt greco proteico", "amount": 150, "amount_g": 150},
             {"ref_id": f"catalog:{oil['id']}", "name": oil["name"], "amount": 10, "amount_g": 10}]
    agent(call("save_meal_template", name="Post-allenamento", meal_type="colazione", items=items))
    ev = chat(client, "salva la colazione")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert searched == ["Yogurt greco proteico"]                 # server restarted: search repeated by name
    confirm(client, ev[0]["conversation_id"], pending["id"])
    saved_ = client.get("/api/food/saved").json()["meals"][0]
    yog = next(i for i in saved_["items"] if i["ref_id"] == "8001234")
    assert yog["brand"] == "Marca" and yog["base_protein_100g"] == 10.0 and yog["amount_g"] == 150
    assert any(i["source"] == "catalog" for i in saved_["items"])

    # made-up id: error to the model, no proposal
    agent(call("log_meal", items=[{"ref_id": "999", "name": "Boh", "amount": 1, "amount_g": 50}]), Turn(text="ok"))
    ev = chat(client, "registra")
    assert not any(e["type"] == "pending" for e in ev)


@MEALS_IN_LIBREMEAL
def test_ai_estimates_are_marked(client, agent, monkeypatch):
    """An item not found in the DB: from the analysis it gets an «ai:» id, or the assistant declares it with the values."""
    from app.food import lookup
    foods = [fake_item(ref_id=None, name="Torta della nonna", base_calories_100g=380)]
    lookup.remember_foods(foods)
    ref = foods[0]["ref_id"]
    assert ref.startswith("ai:") and foods[0]["source"] == "ai"
    agent(call("log_meal", items=[{"ref_id": ref, "name": "Torta della nonna", "amount": 100, "amount_g": 100},
                                  {"name": "Piadina della zia", "amount": 1, "unit": "pz", "amount_g": 120,
                                   "estimated_amount": True, "calories_100g": 300, "protein_100g": 8,
                                   "carbs_100g": 50, "fat_100g": 8, "fiber_100g": 2}]))
    ev = chat(client, "torta e piadina")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    confirm(client, ev[0]["conversation_id"], pending["id"])
    items = client.get("/api/meals").json()["meals"][0]["items"]
    assert [(i["source"], i["ref_id"]) for i in items] == [("ai", None), ("ai", None)]
    assert items[0]["calories"] == pytest.approx(380) and items[1]["calories"] == pytest.approx(360)

    # without ref_id the values are needed
    agent(call("log_meal", items=[{"name": "Boh", "amount": 1, "amount_g": 50}]), Turn(text="ok"))
    ev = chat(client, "registra")
    assert not any(e["type"] == "pending" for e in ev)


@MEALS_IN_LIBREMEAL
def test_log_day_meals_one_preview_for_the_whole_day(client, agent):
    from app.food import lookup
    lookup.remember_foods([fake_item()])
    agent(call("log_day_meals", day="2026-11-10", meals=[
        {"meal_type": "colazione", "items": [BANANA]},
        {"meal_type": "pranzo", "items": [BANANA], "time": "13:30"},
        {"meal_type": "cena", "items": [BANANA]}]))
    ev = chat(client, "oggi: banana a colazione, a pranzo alle 13:30 e a cena")
    pending = [e["action"] for e in ev if e["type"] == "pending"]
    assert len(pending) == 1 and "3 pasti del 10/11/2026" in pending[0]["title"]
    assert any(d.startswith("Pranzo · 13:30") for d in pending[0]["details"])
    assert client.get("/api/meals").json()["meals"] == []

    confirm(client, ev[0]["conversation_id"], pending[0]["id"])
    got = {m["meal_type"]: m["local_time"][:16] for m in client.get("/api/meals").json()["meals"]}
    assert got == {"colazione": "2026-11-10T08:00", "pranzo": "2026-11-10T13:30", "cena": "2026-11-10T21:00"}

    client.post(f"/api/agent/actions/{pending[0]['id']}/undo")
    assert client.get("/api/meals").json()["meals"] == []


@MEALS_IN_LIBREMEAL
def test_log_day_meals_adds_to_existing_meal_and_undo_restores_it(client, agent):
    from app.food import lookup
    lookup.remember_foods([fake_item(ref_id="m1", name="Mela"), fake_item(ref_id="p1", name="Pera")])
    cena = client.post("/api/meals", json={"eaten_at": "2026-11-10T21:00", "meal_type": "cena", "raw_text": "pasta",
                                           "items": [fake_item(name="Pasta")]}).json()

    agent(call("log_day_meals", day="2026-11-10", meals=[
        {"meal_type": "pranzo", "items": [{**BANANA, "ref_id": "m1", "name": "Mela"}]},
        {"meal_type": "cena", "items": [{**BANANA, "ref_id": "p1", "name": "Pera"}]}]))
    ev = chat(client, "a pranzo una mela e a cena anche una pera")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    confirm(client, ev[0]["conversation_id"], pending["id"])
    meals = {m["meal_type"]: m for m in client.get("/api/meals").json()["meals"]}
    assert len(meals) == 2 and meals["cena"]["id"] == cena["id"]
    assert [i["name"] for i in meals["cena"]["items"]] == ["Pasta", "Pera"]

    client.post(f"/api/agent/actions/{pending['id']}/undo")
    left = client.get("/api/meals").json()["meals"]
    assert [(m["id"], [i["name"] for i in m["items"]], m["raw_text"]) for m in left] == [(cena["id"], ["Pasta"], "pasta")]


@MEALS_IN_LIBREMEAL
def test_meal_item_update_and_undo(client, agent):
    meal = client.post("/api/meals", json={"items": [fake_item(), fake_item(name="Mela", amount_g=150)]}).json()
    item_id = meal["items"][0]["id"]
    agent(call("update_meal_item", item_id=item_id, amount_g=200))
    ev = chat(client, "erano 200 g di banana")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    old, new = pending["details"][:2]
    assert old["label"] == "Prima" and old["items"][0].startswith("Banana — 1 pz (118 g)")
    assert new["label"] == "Dopo" and new["items"][0].startswith("Banana — 200 g")
    confirm(client, ev[0]["conversation_id"], pending["id"])
    after = client.get(f"/api/meals/{meal['id']}").json()
    assert after["items"][0]["amount_g"] == 200 and after["items"][0]["calories"] == pytest.approx(178)
    assert after["items"][0]["unit"] == "g" and after["items"][0]["amount"] == 200        # from «1 pz» to «200 g»

    client.post(f"/api/agent/actions/{pending['id']}/undo")
    restored = client.get(f"/api/meals/{meal['id']}").json()
    assert restored["items"][0]["amount_g"] == 118 and len(restored["items"]) == 2


@MEALS_IN_LIBREMEAL
def test_meal_item_per100_values_and_undo(client, agent):
    meal = client.post("/api/meals", json={"items": [fake_item(name="Mela", amount_g=200, base_fiber_100g=0)]}).json()
    item_id = meal["items"][0]["id"]
    agent(call("update_meal_item", item_id=item_id, base_fiber_100g=2.4))
    ev = chat(client, "metti le fibre alla mela")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    old, new = pending["details"][:2]
    assert [old["label"], new["label"]] == ["Prima", "Dopo"] and len(old["items"]) == len(new["items"]) == 2
    assert old["items"][0] == new["items"][0]                                          # same amount
    assert "fibre 0" in old["items"][1] and "fibre 2.4" in new["items"][1]             # same position
    assert " del " in pending["title"] and f"pasto {meal['id']}" not in pending["title"]    # description, not the id
    confirm(client, ev[0]["conversation_id"], pending["id"])
    it = client.get(f"/api/meals/{meal['id']}").json()["items"][0]
    assert it["base_fiber_100g"] == 2.4 and it["fiber"] == pytest.approx(4.8)
    assert it["base_calories_100g"] == 89 and it["amount_g"] == 200        # the rest does not change

    client.post(f"/api/agent/actions/{pending['id']}/undo")
    assert client.get(f"/api/meals/{meal['id']}").json()["items"][0]["base_fiber_100g"] == 0


@MEALS_IN_LIBREMEAL
def test_meal_item_rename_and_undo(client, agent):
    meal = client.post("/api/meals", json={"items": [fake_item(name="Beef, ground", amount_g=150)]}).json()
    item_id = meal["items"][0]["id"]
    agent(call("update_meal_item", **{"item_id": item_id, "name": "  Fettine di  manzo "}))
    ev = chat(client, "chiamala fettine di manzo")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    old, new = pending["details"][:2]
    assert old["items"][0].startswith("Beef, ground —") and new["items"][0].startswith("Fettine di manzo —")
    confirm(client, ev[0]["conversation_id"], pending["id"])
    it = client.get(f"/api/meals/{meal['id']}").json()["items"][0]
    assert it["name"] == "Fettine di manzo" and it["amount_g"] == 150          # only the name changes

    client.post(f"/api/agent/actions/{pending['id']}/undo")
    assert client.get(f"/api/meals/{meal['id']}").json()["items"][0]["name"] == "Beef, ground"


def test_meal_item_rename_route(client):
    meal = client.post("/api/meals", json={"items": [fake_item()]}).json()
    path = f"/api/meal-items/{meal['items'][0]['id']}"
    r = client.patch(path, json={"name": " Banana  matura "})
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["name"] == "Banana matura" and r.json()["items"][0]["amount_g"] == 118
    assert client.patch(path, json={"name": "   "}).status_code == 400

def test_write_limit_per_message(client, agent):
    ids = [add_run(client, external_id=f"r{i}", start=None) for i in range(1)]
    turn = Turn(tool_calls=[ToolCall(id=f"c{i}", name="update_activity",
                                     args={"activity_id": ids[0], "title": f"t{i}"}) for i in range(7)])
    agent(turn)
    ev = chat(client, "rinomina tante volte")
    assert sum(e["type"] == "pending" for e in ev) == 5


# ---------- new REST routes ----------

def test_activity_and_meal_rest_routes(client):
    r = client.post("/api/activities", json={"exercise_type": "strength", "start_time": "2026-11-10T18:00",
                                             "duration_s": 3600, "title": "Palestra"})
    assert r.status_code == 200
    act = r.json()
    assert act["exercise_type"] == "strength" and act["duration_s"] == 3600
    assert client.patch(f"/api/activities/{act['id']}", json={"title": "Gambe"}).json()["title"] == "Gambe"
    assert client.patch(f"/api/activities/{act['id']}", json={"exercise_type": "nuoto"}).status_code == 422
    assert client.post("/api/activities", json={"exercise_type": "running", "start_time": "2099-01-01T10:00",
                                                "duration_s": 60}).status_code == 422
    assert client.delete(f"/api/activities/{act['id']}").status_code == 200
    assert client.delete(f"/api/activities/{act['id']}").status_code == 404

    meal = client.post("/api/meals", json={"items": [fake_item()]}).json()
    item_id = meal["items"][0]["id"]
    assert client.patch(f"/api/meals/{meal['id']}", json={"meal_type": "cena"}).json()["meal_type"] == "cena"
    added = client.post(f"/api/meals/{meal['id']}/items", json={"items": [fake_item(name="Mela")]}).json()
    assert len(added["items"]) == 2
    assert client.delete(f"/api/meal-items/{item_id}").json()["items"][0]["name"] == "Mela"
    last = client.delete(f"/api/meal-items/{added['items'][1]['id']}").json()
    assert last["deleted_meal"] == meal["id"]
    assert client.get(f"/api/meals/{meal['id']}").status_code == 404


# ---------- Gemini adapter (no network) ----------

def test_gemini_adapter_roundtrip(monkeypatch):
    from google.genai import types

    from app.agent.providers.gemini import GeminiProvider
    from app.agent.types import Msg, ToolSpec

    g = GeminiProvider(model="gemini-test", api_key="fake")
    sent = {}

    def fake_generate(model, contents, config):
        sent.update(model=model, contents=contents, config=config)
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(role="model", parts=[
                types.Part(text="ragiono", thought=True),
                types.Part(function_call=types.FunctionCall(name="now", args={}), thought_signature=b"sig"),
            ]))],
            usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=10,
                                                                      candidates_token_count=3))
    monkeypatch.setattr(g.client.models, "generate_content", fake_generate)

    history = [
        Msg(role="user", text="ciao"),
        Msg(role="assistant", tool_calls=[ToolCall(id="1", name="a", args={}, meta={"thought_signature": "c2ln"}),
                                          ToolCall(id="2", name="b", args={"x": 1})]),
        Msg(role="tool", tool_call_id="1", name="a", result=[1, 2]),
        Msg(role="tool", tool_call_id="2", name="b", result={"ok": True}),
    ]
    turn = g.complete("sys", history, [ToolSpec("now", "ora", {"type": "object", "properties": {}})])

    contents = sent["contents"]
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1].parts[0].thought_signature == b"sig"               # sent back
    assert [p.function_response.name for p in contents[2].parts] == ["a", "b"]   # grouped responses
    assert contents[2].parts[0].function_response.response == {"result": [1, 2]}
    assert sent["config"].automatic_function_calling.disable is True
    assert sent["config"].tools[0].function_declarations[0].name == "now"

    assert turn.text == ""                                                # the "thought" is not text
    assert turn.tool_calls[0].name == "now" and turn.tool_calls[0].meta["thought_signature"] == "c2ln"
    assert turn.usage == {"input": 10, "output": 3}


def test_agent_adds_and_deletes_manual_sleep_with_undo(client, agent):
    p = agent(call("add_sleep", start="2026-01-10T23:30", end="2026-01-11T07:00", awake_min=20))
    ev = chat(client, "ieri ho dormito dalle 23:30 alle 7")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert "sonno a mano" in pending["title"]
    p.turns.append(Turn(text="Fatto."))
    confirm(client, ev[0]["conversation_id"], pending["id"])
    sleep = client.get("/api/sleep").json()["sleep"]
    assert len(sleep) == 1 and sleep[0]["source"] == "manual" and sleep[0]["duration_min"] == 430
    assert client.post(f"/api/agent/actions/{pending['id']}/undo").json()["status"] == "undone"
    assert client.get("/api/sleep").json()["sleep"] == []

    sid = client.post("/api/sleep", json={"start": "2026-01-11T23:00", "end": "2026-01-12T06:30"}).json()["id"]
    p.turns.append(Turn(tool_calls=[ToolCall(id="d1", name="delete_sleep", args={"sleep_id": sid})]))
    ev = chat(client, "cancella il sonno di stanotte")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    p.turns.append(Turn(text="Eliminato."))
    confirm(client, ev[0]["conversation_id"], pending["id"])
    assert client.get("/api/sleep").json()["sleep"] == []
    client.post(f"/api/agent/actions/{pending['id']}/undo")
    restored = client.get("/api/sleep").json()["sleep"]
    assert len(restored) == 1 and restored[0]["local_start"].startswith("2026-01-11T23:00")


@MEALS_IN_LIBREMEAL
def test_move_meal_item_api_and_agent_undo(client, agent):
    day = "2026-01-10"
    lunch = client.post("/api/meals", json={"meal_type": "pranzo", "eaten_at": f"{day}T13:00",
                                            "items": [fake_item(name="Pasta"), fake_item(name="Mela")]}).json()
    dinner = client.post("/api/meals", json={"meal_type": "cena", "eaten_at": f"{day}T20:00",
                                             "items": [fake_item(name="Pane")]}).json()
    mela = next(i for i in lunch["items"] if i["name"] == "Mela")
    out = client.post(f"/api/meal-items/{mela['id']}/move", json={"meal_id": dinner["id"]}).json()
    assert out["deleted_meal"] is None and {i["name"] for i in out["meal"]["items"]} == {"Pane", "Mela"}
    assert client.post(f"/api/meal-items/{mela['id']}/move", json={"meal_id": 9999}).status_code == 404

    pasta = next(i for i in lunch["items"] if i["name"] == "Pasta")
    p = agent(call("move_meal_item", item_id=pasta["id"], meal_id=dinner["id"]))
    ev = chat(client, "la pasta l'ho mangiata a cena")
    pending = next(e for e in ev if e["type"] == "pending")["action"]
    assert "Sposta «Pasta»" in pending["title"] and "eliminato" in " ".join(pending["details"])
    p.turns.append(Turn(text="Spostata."))
    confirm(client, ev[0]["conversation_id"], pending["id"])
    meals_now = client.get(f"/api/meals?start={day}&end={day}").json()["meals"]
    assert len(meals_now) == 1 and len(meals_now[0]["items"]) == 3              # the empty lunch is gone
    client.post(f"/api/agent/actions/{pending['id']}/undo")
    meals_now = {m["meal_type"]: {i["name"] for i in m["items"]} for m in client.get(f"/api/meals?start={day}&end={day}").json()["meals"]}
    assert meals_now == {"pranzo": {"Pasta"}, "cena": {"Pane", "Mela"}}
