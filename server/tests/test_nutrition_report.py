"""Report settimanale dell'alimentazione: stessa macchina del coach, prompt, tabella e dati suoi."""
from datetime import datetime, timedelta

from app import coach, config, nutrition_report
from app.agent.types import Turn

from .factories import make_run
from .test_agent import agent, call  # noqa: F401  (fixture)
from .test_coach import last_week
from .test_food import fake_item


def test_nutrition_report_has_its_own_prompt_and_table(client, agent):
    p = agent(call("nutrition_score", weeks=2), Turn(text="## In breve\nBuona settimana a tavola."))
    week = last_week()
    r = client.post(f"/api/nutrition/reports/generate?week_start={week}")
    assert r.status_code == 200, r.text
    assert r.json()["content"].startswith("## In breve")
    assert "nutrizionista" in p.calls[0]["system"] and "nutrition_score" in p.calls[0]["tools"]
    assert client.get("/api/nutrition/reports").json()["reports"][0]["week_start"] == week.isoformat()
    assert client.get("/api/coach/reports").json()["reports"] == []                  # tabelle separate


def test_nutrition_report_needs_meals_not_runs(client, agent):
    p = agent(Turn(text="Report alimentazione"))
    now = datetime.now(config.LOCAL_TZ)
    monday_noon = datetime.combine(coach.monday(now.date()), datetime.min.time(), now.tzinfo) + timedelta(hours=12)
    start = datetime.combine(last_week(), datetime.min.time(), now.tzinfo) + timedelta(days=2, hours=7)
    client.post("/api/ingest/runs", json={"runs": [make_run(start=start)]})
    assert nutrition_report.maybe_generate(monday_noon) is None                     # solo corse: niente report
    client.post("/api/meals", json={"eaten_at": start.replace(tzinfo=None).isoformat(), "items": [fake_item()]})
    assert nutrition_report.maybe_generate(monday_noon)["content"] == "Report alimentazione"
    assert nutrition_report.maybe_generate(monday_noon) is None and len(p.calls) == 1


def test_coach_prompt_defers_nutrition_details():
    assert "report dell'alimentazione" in coach.SYSTEM
    assert nutrition_report.NUTRITION in coach.KINDS
