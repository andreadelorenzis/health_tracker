"""Weekly nutrition report: same machinery as the coach, its own prompt, table and data."""
from datetime import datetime, timedelta

from app import coach, config, nutrition_report
from app.agent.types import Turn

from .factories import make_run
from .test_agent import MEALS_IN_LIBREMEAL, agent, call  # noqa: F401  (fixture)
from .test_coach import last_week
from .test_food import fake_item


@MEALS_IN_LIBREMEAL
def test_nutrition_report_has_its_own_prompt_and_table(client, agent):
    p = agent(call("nutrition_score", weeks=2), Turn(text="## In breve\nBuona settimana a tavola."))
    week = last_week()
    r = client.post(f"/api/nutrition/reports/generate?week_start={week}")
    assert r.status_code == 200, r.text
    assert r.json()["content"].startswith("## In breve")
    assert "nutrizionista" in p.calls[0]["system"] and "nutrition_score" in p.calls[0]["tools"]
    assert client.get("/api/nutrition/reports").json()["reports"][0]["week_start"] == week.isoformat()
    assert client.get("/api/coach/reports").json()["reports"] == []                  # separate tables


def test_nutrition_report_needs_meals_not_runs(client, agent):
    p = agent(Turn(text="Report alimentazione"))
    now = datetime.now(config.LOCAL_TZ)
    monday_noon = datetime.combine(coach.monday(now.date()), datetime.min.time(), now.tzinfo) + timedelta(hours=12)
    start = datetime.combine(last_week(), datetime.min.time(), now.tzinfo) + timedelta(days=2, hours=7)
    client.post("/api/ingest/runs", json={"runs": [make_run(start=start)]})
    assert nutrition_report.maybe_generate(monday_noon) is None                     # runs only: no report
    client.post("/api/meals", json={"eaten_at": start.replace(tzinfo=None).isoformat(), "items": [fake_item()]})
    assert nutrition_report.maybe_generate(monday_noon)["content"] == "Report alimentazione"
    assert nutrition_report.maybe_generate(monday_noon) is None and len(p.calls) == 1


def test_personality_is_saved_and_added_to_reports_and_chat(client, agent):
    from app import personality
    from app.agent import loop
    assert client.get("/api/personality").json()["personality"] == "standard"
    listed = client.get("/api/personality").json()["personalities"]
    assert len(listed) == 18
    assert [p["id"] for p in listed if p["group"] == "main"] == ["standard", "motivatore", "critico"]
    assert [p["id"] for p in listed[:3]] == ["standard", "motivatore", "critico"]
    assert client.put("/api/personality", json={"personality": "boh"}).status_code >= 400
    standard_chat = loop.system_prompt()
    p = agent(call("nutrition_score", weeks=2), Turn(text="## In breve\nNormale."))
    client.post(f"/api/nutrition/reports/generate?week_start={last_week()}")
    assert p.calls[-1]["system"] == nutrition_report.SYSTEM                 # Standard: prompt identical to before
    assert personality.prompt_suffix() == ""
    assert client.put("/api/personality", json={"personality": "sergente"}).json()["personality"] == "sergente"
    p = agent(Turn(text="## In breve\nMUOVI IL CULO, RECLUTA."), Turn(text="## In breve\nSOLDATO!"))
    client.post(f"/api/nutrition/reports/generate?week_start={last_week()}")
    client.post(f"/api/coach/reports/generate?week_start={last_week()}")
    assert all("sergente istruttore" in c["system"] for c in p.calls)
    assert p.calls[0]["system"].startswith(nutrition_report.SYSTEM) and p.calls[1]["system"].startswith(coach.SYSTEM)
    chat = loop.system_prompt()
    assert chat.startswith(standard_chat) and "sergente istruttore" in chat
    client.put("/api/personality", json={"personality": "standard"})
    assert loop.system_prompt() == standard_chat


def test_coach_prompt_defers_nutrition_details():
    assert "report dell'alimentazione" in coach.SYSTEM
    assert nutrition_report.NUTRITION in coach.KINDS
