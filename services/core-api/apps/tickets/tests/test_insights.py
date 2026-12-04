"""What the figures of a view's tickets are said to show."""

from dataclasses import replace
from datetime import date

import pytest

from apps.tickets.domain.insights import (
    AgeRow,
    FindingCode,
    FlowDay,
    Share,
    TicketSummary,
    findings_of,
)
from apps.tickets.tests.test_router import make_thresholds

TH = make_thresholds().reports
QUIET = TicketSummary(
    total=20,
    due_soon=0,
    late=0,
    at_risk_unowned=0,
    by_step={},
    by_status=[],
    by_priority=[],
    by_team=[],
    by_owner=[],
    by_category=[],
    age_bounds=[1, 3, 7],
    ages=[],
    flow=[],
)


def codes(figures):
    return [f.code for f in findings_of(figures, TH)]


def flow(opened, finished):
    return [FlowDay(date(2026, 12, 4), opened, finished, 0)]


def test_figures_with_nothing_unusual_have_no_findings():
    assert codes(QUIET) == []


@pytest.mark.parametrize(
    ("opened", "finished", "expected"),
    [
        (9, 4, [FindingCode.BACKLOG_GROWING]),
        (4, 9, [FindingCode.BACKLOG_SHRINKING]),
        (6, 5, []),
        (3, 0, []),
    ],
)
def test_a_few_tickets_or_a_small_gap_is_not_a_trend(opened, finished, expected):
    assert codes(replace(QUIET, flow=flow(opened, finished))) == expected


def test_a_team_late_no_more_often_than_the_rest_is_not_singled_out():
    even = [Share("a", "A", 10, 2, 0), Share("b", "B", 10, 2, 0)]
    assert FindingCode.LATE_TEAM not in codes(replace(QUIET, late=4, by_team=even))


def test_a_team_late_more_often_than_the_rest_is_named():
    teams = [Share("a", "A", 10, 6, 0), Share("b", "B", 10, 1, 0)]
    [found] = [
        f
        for f in findings_of(replace(QUIET, late=7, by_team=teams), TH)
        if f.code == FindingCode.LATE_TEAM
    ]
    assert (found.key, found.count, found.of) == ("a", 6, 10)


def test_one_late_ticket_in_a_tiny_team_is_not_a_pattern():
    teams = [Share("a", "A", 1, 1, 0), Share("b", "B", 19, 0, 0)]
    assert FindingCode.LATE_TEAM not in codes(replace(QUIET, late=1, by_team=teams))


def test_tickets_nobody_has_are_not_an_overloaded_owner():
    owners = [Share("", "", 15, 0, 0), Share("a", "a", 3, 0, 0), Share("b", "b", 2, 0, 0)]
    assert codes(replace(QUIET, by_owner=owners)) == []


def test_an_owner_with_far_more_than_the_others_is_named():
    owners = [Share("a", "a", 9, 0, 0), Share("b", "b", 3, 0, 0)]
    [found] = findings_of(replace(QUIET, by_owner=owners), TH)
    assert (found.code, found.key, found.count, found.of) == ("owner_overloaded", "a", 9, 3)


def test_the_worst_finding_comes_first():
    figures = replace(
        QUIET,
        late=1,
        due_soon=1,
        flow=flow(4, 9),
        ages=[AgeRow("take", [0, 0, 0, 1])],
    )
    assert codes(figures) == [
        FindingCode.LATE,
        FindingCode.AGING,
        FindingCode.BACKLOG_SHRINKING,
    ]
