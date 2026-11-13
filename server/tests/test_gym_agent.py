"""Tool dell'assistente per la palestra: durante l'allenamento si modifica la sessione, non il workout."""
from app.agent import loop
from app.agent.types import ToolCall, Turn

from .test_agent import agent, call, chat, confirm, events  # noqa: F401
from .test_gym import BLUEPRINT


def pending_of(ev):
    return next(e for e in ev if e["type"] == "pending")["action"]


def test_create_template_and_session_flow(client, agent):
    blocks = BLUEPRINT["blocks"]
    agent(Turn(tool_calls=[ToolCall(id="t1", name="create_workout_template", args={"name": "Spinta A", "blocks": blocks})]))
    ev = chat(client, "creami il workout spinta")
    p = pending_of(ev)
    assert "Crea il workout «Spinta A»" == p["title"] and any("Panca piana con bilanciere" in d for d in p["details"])
    confirm(client, ev[0]["conversation_id"], p["id"])
    t = client.get("/api/gym/templates").json()["templates"][0]

    agent(call("start_workout_session", template_id=t["id"]))
    ev = chat(client, "iniziamo", conversation_id=ev[0]["conversation_id"])
    confirm(client, ev[0]["conversation_id"], pending_of(ev)["id"])
    s = client.get("/api/gym/sessions/active").json()["session"]
    assert s and s["source"] == "assistant"

    # il system prompt sa che c'è un allenamento in corso e qual è la serie corrente
    prompt = loop.system_prompt()
    assert "ALLENAMENTO IN CORSO" in prompt and s["exercises"][0]["sets"][0]["id"] in prompt

    # durante l'allenamento: modificare il workout viene rifiutato già in anteprima
    p2 = agent(Turn(tool_calls=[ToolCall(id="t2", name="update_workout_template", args={"template_id": t["id"], "name": "Altro"})]),
               Turn(text="ok"))
    ev = chat(client, "rinomina il workout", conversation_id=ev[0]["conversation_id"])
    assert not any(e["type"] == "pending" for e in ev)
    assert "allenamento in corso" in p2.calls[1]["messages"][-1].result["error"]

    # la sessione invece sì: serie fatta con 10 ripetizioni
    set_id = s["exercises"][0]["sets"][1]["id"]
    agent(call("update_session_set", set_id=set_id, status="done", reps=10, weight_kg=72.5))
    ev = chat(client, "fatte 10 con 72,5", conversation_id=ev[0]["conversation_id"])
    act = pending_of(ev)
    assert "serie 2" in act["title"]
    confirm(client, ev[0]["conversation_id"], act["id"])
    after = client.get(f"/api/gym/sessions/{s['id']}").json()
    done = after["exercises"][0]["sets"][1]
    assert (done["status"], done["reps"], done["weight_kg"]) == ("done", 10, 72.5)
    assert client.get(f"/api/gym/templates/{t['id']}").json()["blocks"][0]["exercises"][0]["sets"][1]["reps"] == 8

    # annulla: la serie torna pianificata
    client.post(f"/api/agent/actions/{act['id']}/undo")
    assert client.get(f"/api/gym/sessions/{s['id']}").json()["exercises"][0]["sets"][1]["status"] == "planned"

    # aggiunge stretching e termina
    agent(Turn(tool_calls=[ToolCall(id="x1", name="edit_workout_session",
                                    args={"session_id": s["id"], "action": "add_exercise", "exercise_id": "Hamstring_Stretch",
                                          "sets": 2, "duration_s": 30})]))
    ev = chat(client, "aggiungi stretching femorali", conversation_id=ev[0]["conversation_id"])
    confirm(client, ev[0]["conversation_id"], pending_of(ev)["id"])
    assert client.get(f"/api/gym/sessions/{s['id']}").json()["exercises"][-1]["name"] == "Allungamento femorali"

    agent(call("edit_workout_session", session_id=s["id"], action="finish", rpe=8))
    ev = chat(client, "ho finito", conversation_id=ev[0]["conversation_id"])
    confirm(client, ev[0]["conversation_id"], pending_of(ev)["id"])
    assert client.get("/api/gym/sessions/active").json()["session"] is None
    assert "ALLENAMENTO IN CORSO" not in loop.system_prompt()


def test_read_tools_and_measurements(client, agent):
    p = agent(call("search_exercises", q="squat", limit=3), call("add_measurement", kind="waist", value=81))  # noqa
    ev = chat(client, "cerca squat e registra la vita a 81")
    found = p.calls[1]["messages"][-1].result["exercises"]
    assert found and all("quat" in e["name_en"].lower() or "quat" in e["name"].lower() for e in found)
    act = pending_of(ev)
    assert act["title"] == "Registra la misura: Vita 81 cm"
    confirm(client, ev[0]["conversation_id"], act["id"])
    assert client.get("/api/gym/measurements").json()["measurements"][0]["value"] == 81
