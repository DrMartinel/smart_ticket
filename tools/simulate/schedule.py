"""Which days the run acts out and what is special about each: a weekly rhythm with outages, security, staffing and audit days."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

# What a day can hold beyond the everyday work.
SETUP = "setup"
SECURITY = "security"
OUTAGE = "outage"
CLOUD_CHANGES = "cloud_changes"
KNOWLEDGE = "knowledge"
WEEK_END = "week_end"
STAFFING = "staffing"
ACCESS = "access"
ORG = "org"
SECOND_OUTAGE = "second_outage"
WRAP_UP = "wrap_up"

# The outages, each a cloud-sim scenario: what customers would call it, and who notices.
OUTAGES = {
    OUTAGE: (
        "slow-database",
        "Sao Mai orders database slow",
        "storage",
        "saomai-prod Postgres volume",
        ["lan.nt"],
    ),
    SECOND_OUTAGE: (
        "hung-cache",
        "Hoa Binh shop pages time out",
        "compute",
        "hbr-web cache-01",
        ["minh.hbr", "thao.hbr"],
    ),
}

# What the n-th working day after setup holds; longer runs repeat the pattern.
WORKDAY_PATTERN = [
    [SECURITY],
    [OUTAGE],
    [CLOUD_CHANGES],
    [KNOWLEDGE],
    [STAFFING],
    [ACCESS],
    [SECOND_OUTAGE],
    [ORG],
    [KNOWLEDGE],
    [],
]


@dataclass(frozen=True)
class Day:
    """One simulated day: its number, the date it will carry, and what happens on it."""

    number: int
    date: dt.date
    events: list[str] = field(default_factory=list)
    asks: int = 6

    @property
    def is_weekend(self) -> bool:
        return self.date.weekday() >= 5

    @property
    def label(self) -> str:
        return f"{self.date:%a %d %b}"


def plan(days: int, today: dt.date, scale: str) -> list[Day]:
    """The run's days, oldest first, ending today: setup first, special events on working days,
    the week's reports on Fridays, a wrap-up last."""
    weekday_asks = 3 if scale == "smoke" else 7
    out: list[Day] = []
    workday = 0
    for n in range(1, days + 1):
        date = today - dt.timedelta(days=days - n)
        weekend = date.weekday() >= 5
        events: list[str] = []
        if n == 1:
            events = [SETUP]
        elif not weekend:
            events = list(WORKDAY_PATTERN[workday % len(WORKDAY_PATTERN)])
            workday += 1
        if date.weekday() == 4 and n != 1:
            events.append(WEEK_END)
        if n == days:
            events.append(WRAP_UP)
        asks = 1 if weekend else weekday_asks
        if date.weekday() == 0:
            asks += 2
        if date.day >= 28 or date.day <= 2:
            asks += 1
        out.append(Day(n, date, events, asks))
    return out
