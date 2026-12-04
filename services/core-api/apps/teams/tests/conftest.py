"""The F2 Background: team "network" (least_loaded) with duc.tm (lead, 6 open), khoa.lv (4 open),
nam.pt (2 open, on leave today) and vy.tt (unavailable, 3 open); plus a reviewer and a manager."""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest

from apps.accounts.models import Department, User, UserRole
from apps.lifecycle.tests.conftest import make_ticket
from apps.lifecycle.domain.vocabulary import PipelineStatus
from apps.teams.models import Leave
from apps.teams.services.assignment import today
from apps.teams.testing import join
from apps.tickets.models import Ticket

_numbers = itertools.count(1)


def person(username: str, role: UserRole = UserRole.TECHNICIAN) -> User:
    return User.objects.create_user(
        username=username, password="x", role=role.value, email=f"{username}@example.test"
    )


def open_tickets(user: User, count: int, reporter: User) -> None:
    for _ in range(count):
        Ticket.objects.create(
            public_id=f"TKT-OPEN-{next(_numbers):06d}",
            reporter=reporter,
            subject_masked="earlier work",
            body_masked="earlier work",
            pii_level="routine",
            assigned_to=user,
        )


@dataclass
class Network:
    team: Department
    people: dict[str, User]


@pytest.fixture
def network(db) -> Network:
    team = Department.objects.get(slug="network")
    people = {
        "duc": person("duc.tm"),
        "khoa": person("khoa.lv"),
        "nam": person("nam.pt"),
        "vy": person("vy.tt"),
        "ha": person("ha.vt"),
        "huy": person("huy.pq", UserRole.MANAGER),
        "lan": person("lan.nt", UserRole.EMPLOYEE),
        "anh": person("anh.lh", UserRole.SECURITY),
    }
    for key in ("duc", "khoa", "nam", "vy"):
        join(team, people[key], lead=key == "duc")
    people["vy"].is_available = False
    people["vy"].save(update_fields=["is_available"])
    join("access", people["ha"], lead=True)
    for key, count in (("duc", 6), ("khoa", 4), ("nam", 2), ("vy", 3)):
        open_tickets(people[key], count, people["lan"])
    Leave.objects.create(
        user=people["nam"],
        starts_on=today(),
        ends_on=today() + timedelta(days=1),
        created_by=people["nam"],
    )
    return Network(team, people)


def handed_off(reporter: User, **fields: Any) -> Ticket:
    """A ticket the pipeline has put at `pending_review`, with `fields` set."""
    ticket = make_ticket(reporter, at=PipelineStatus.PENDING_REVIEW)
    if fields:
        for name, value in fields.items():
            setattr(ticket, name, value)
        ticket.save(update_fields=list(fields))
    return ticket
