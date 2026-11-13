"""Report del coach, con il provider finto dei test dell'assistente."""
from datetime import date, datetime, timedelta

from app import coach, config
from app.agent.types import Turn

from .factories import make_run
from .test_agent import agent, call  # noqa: F401  (fixture)


def last_week() -> date:
    return coach.monday(datetime.now(config.LOCAL_TZ).date()) - timedelta(days=7)


def test_due_week_only_after_monday_6am():
    tz = config.LOCAL_TZ
    assert coach.due_week(datetime(2026, 11, 9, 5, 59, tzinfo=tz)) is None          # lunedì, troppo presto
    assert coach.due_week(datetime(2026, 11, 9, 6, 0, tzinfo=tz)) == date(2026, 11, 2)
    assert coach.due_week(datetime(2026, 11, 13, 2, 0, tzinfo=tz)) == date(2026, 11, 2)
    assert coach.due_week(datetime(2026, 11, 15, 23, 0, tzinfo=tz)) == date(2026, 11, 2)


def test_generate_uses_read_tools_and_is_idempotent(client, agent):
    p = agent(call("running_summary", period="week", count=5), call("delete_activity", activity_id=1),
              Turn(text="## In breve\nSettimana tranquilla."))
    week = last_week()
    r = client.post(f"/api/coach/reports/generate?week_start={week}")
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["week_start"] == week.isoformat() and report["content"].startswith("## In breve")
    assert report["week_end"] == (week + timedelta(days=6)).isoformat()

    # solo tool di lettura: quello di scrittura non viene offerto e, se chiamato, viene rifiutato
    assert "delete_activity" not in p.calls[0]["tools"] and "running_summary" in p.calls[0]["tools"]
    assert "non permesso" in p.calls[2]["messages"][-1].result["error"]
    assert week.strftime("%d/%m/%Y") in p.calls[0]["messages"][0].text
    assert client.get("/api/agent/conversations").json()["conversations"] == []     # nessuna chat salvata

    assert client.get("/api/coach/reports/latest").json()["report"]["id"] == report["id"]
    # senza force restituisce quello che c'è, senza chiamare il modello
    again = client.post(f"/api/coach/reports/generate?week_start={week}&force=false").json()
    assert again["id"] == report["id"] and len(p.calls) == 3
    # rigenerare sostituisce il testo e non crea doppioni
    agent(Turn(text="Nuova versione"))
    new = client.post(f"/api/coach/reports/generate?week_start={week}").json()
    assert new["id"] == report["id"] and new["content"] == "Nuova versione"
    assert len(client.get("/api/coach/reports").json()["reports"]) == 1


def test_current_week_is_refused_and_token_needed(client, agent):
    agent(Turn(text="x"))
    today = datetime.now(config.LOCAL_TZ).date()
    assert client.post(f"/api/coach/reports/generate?week_start={today}").status_code == 400
    assert client.post("/api/coach/reports/generate", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/coach/reports/latest").json() == {"report": None}


def test_maybe_generate_needs_data_and_runs_once(client, agent):
    p = agent(Turn(text="Report automatico"))
    now = datetime.now(config.LOCAL_TZ)
    monday_noon = datetime.combine(coach.monday(now.date()), datetime.min.time(), now.tzinfo) + timedelta(hours=12)
    assert coach.maybe_generate(monday_noon) is None                                # DB vuoto: niente report
    start = datetime.combine(last_week(), datetime.min.time(), now.tzinfo) + timedelta(days=2, hours=7)
    client.post("/api/ingest/runs", json={"runs": [make_run(start=start)]})
    assert coach.maybe_generate(monday_noon)["content"] == "Report automatico"
    assert coach.maybe_generate(monday_noon) is None and len(p.calls) == 1          # c'è già
