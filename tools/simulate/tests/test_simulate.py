"""The simulator's own checks: what people say, which days hold what, and that every route has a scene."""

import datetime as dt
import re
from pathlib import Path

import httpx
import pytest

from tools.simulate import coverage, schedule
from tools.simulate.cast import EVERYONE, SENSITIVE
from tools.simulate.voice import Voice

SIM = Path(__file__).resolve().parents[1]


def voice(tmp_path: Path, key: str = "k") -> Voice:
    return Voice(key, "http://deepseek.invalid", "m", tmp_path / "cache.json")


def test_voice_falls_back_when_the_payload_is_dropped(tmp_path, monkeypatch):
    v = voice(tmp_path)
    monkeypatch.setattr(v, "generate", lambda *a: "I can't log in, please check my password.")
    pasted = next(a for a in SENSITIVE if a.key == "pasted-password")

    said = v.say(
        EVERYONE[pasted.who], pasted.brief, pasted.fallback, must_contain=pasted.must_contain
    )

    assert pasted.must_contain in said
    assert v.reasons == {"payload dropped": 1}


def test_voice_falls_back_when_deepseek_fails(tmp_path, monkeypatch):
    v = voice(tmp_path)

    def down(*a):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(v, "generate", down)

    assert v.say(EVERYONE["lan.nt"], "brief", "scripted") == "scripted"
    assert v.cache == {}


def test_voice_asks_again_after_an_empty_reply(tmp_path, monkeypatch):
    v = voice(tmp_path)
    replies = iter(["", "written on the second try"])
    monkeypatch.setattr(v, "generate", lambda *a: next(replies))

    assert v.say(EVERYONE["lan.nt"], "brief", "scripted") == "written on the second try"
    assert v.reasons == {}


def test_voice_without_a_key_never_calls_out(tmp_path, monkeypatch):
    v = voice(tmp_path, key="")
    monkeypatch.setattr(v, "generate", lambda *a: pytest.fail("called DeepSeek"))

    assert v.say(EVERYONE["lan.nt"], "brief", "scripted") == "scripted"


def test_voice_reuses_what_it_wrote(tmp_path, monkeypatch):
    v = voice(tmp_path)
    monkeypatch.setattr(v, "generate", lambda *a: "written once")
    v.say(EVERYONE["lan.nt"], "brief", "scripted")
    again = voice(tmp_path)
    monkeypatch.setattr(again, "generate", lambda *a: pytest.fail("called DeepSeek again"))

    assert again.say(EVERYONE["lan.nt"], "brief", "scripted") == "written once"


def test_the_first_day_sets_up_and_the_last_wraps_up():
    days = schedule.plan(14, dt.date(2026, 12, 4), "normal")

    assert days[0].events[0] == schedule.SETUP
    assert schedule.WRAP_UP in days[-1].events
    assert days[-1].date == dt.date(2026, 12, 4)
    assert [d.number for d in days] == list(range(1, 15))


def test_setup_runs_once_in_a_long_run():
    days = schedule.plan(30, dt.date(2026, 12, 4), "normal")

    assert [d.number for d in days if schedule.SETUP in d.events] == [1]


def test_weekends_are_quiet():
    days = schedule.plan(14, dt.date(2026, 12, 4), "normal")

    for d in days:
        if d.is_weekend and d.number != 1:
            assert d.asks <= 2
            assert not set(d.events) - {schedule.WRAP_UP}


def test_every_special_day_falls_in_two_weeks():
    days = schedule.plan(14, dt.date(2026, 12, 4), "normal")
    held = {e for d in days for e in d.events}

    assert {e for row in schedule.WORKDAY_PATTERN for e in row} <= held


def scene_paths() -> set[str]:
    """Every /api path written in the simulator, with each {…} part as {}."""
    text = "\n".join(
        p.read_text() for p in [*SIM.glob("scenes/*.py"), SIM / "company.py", SIM / "client.py"]
    )
    return {
        re.sub(r"\{[^}]*\}", "{}", m.split("?")[0]) for m in re.findall(r'"(/api/[^"]*)"', text)
    }


def reaches(route_path: str, written: set[str]) -> bool:
    """A written path reaches a route when either, read as a pattern, matches the other."""
    route = re.compile("^" + re.escape(route_path).replace(re.escape("{}"), "[^/]+") + "$")
    for w in written:
        loose = re.compile("^" + re.escape(w).replace(re.escape("{}"), ".+") + "$")
        if route.match(w) or loose.match(route_path.replace("{}", "x")):
            return True
    return False


def test_every_route_is_simulated_or_listed_as_left_out():
    written = scene_paths()
    unsimulated = [
        r
        for r in coverage.load_routes()
        if r not in coverage.LEFT_OUT and not reaches(r.split(" ", 1)[1], written)
    ]

    assert unsimulated == []


def test_every_left_out_route_still_exists_and_says_why():
    routes = set(coverage.load_routes())

    assert {r for r in coverage.LEFT_OUT if r not in routes} == set()
    assert all(coverage.LEFT_OUT.values())


def test_coverage_matches_concrete_paths_to_their_route():
    hit = coverage.called(
        [("POST", "/api/tickets/T-1/take"), ("GET", "/api/reports/sla.csv?month=2026-12")],
        coverage.load_routes(),
    )

    assert hit == {"POST /api/tickets/{}/take", "GET /api/reports/sla.csv"}
