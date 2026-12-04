"""Named failure scenarios for demos, read from `scenarios.json`, and the director that plays them."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib import resources
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from cloud_sim.cloud import Cloud, Invalid, NotFound, new_request_id
from cloud_sim.faults import TARGETS, FaultKind, Target


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChangeSeed(_Strict):
    """A change the cloud's audit log records on the step's target as the step starts."""

    action: str
    detail: str
    # A customer user's name; null for the cloud's operators.
    user: str | None = None


class StepSeed(_Strict):
    """One fault a scenario adds, when it adds it and when it clears it, and the change it
    records first, if any."""

    kind: FaultKind
    # A server, volume or network name; null for an API fault.
    target: str | None
    params: dict[str, Any]
    after_sec: float = Field(ge=0)
    clear_after_sec: float | None = Field(gt=0)
    change: ChangeSeed | None = None


class ScenarioSeed(_Strict):
    name: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    title: str
    story: str
    # What the presenter asks, and where, while the scenario runs.
    cues: list[str]
    steps: list[StepSeed] = Field(min_length=1)


class ScenarioBook(_Strict):
    scenarios: list[ScenarioSeed]

    @model_validator(mode="after")
    def _names_are_unique(self) -> ScenarioBook:
        names = [s.name for s in self.scenarios]
        if len(set(names)) != len(names):
            raise ValueError("scenario names must be unique")
        if "active" in names:
            raise ValueError("no scenario may be named 'active'")
        return self

    @classmethod
    def packaged(cls) -> ScenarioBook:
        """The scenarios shipped with the package."""
        text = resources.files("cloud_sim").joinpath("scenarios.json").read_text(encoding="utf-8")
        return cls.model_validate(json.loads(text))

    def get(self, name: str) -> ScenarioSeed | None:
        return next((s for s in self.scenarios if s.name == name), None)


class ScenarioError(Exception):
    """A scenario names a resource or params the cloud cannot take."""


class UnknownScenario(Exception):
    """No scenario has this name."""


@dataclass
class _Step:
    seed: StepSeed
    target_id: str | None
    fault_id: str | None = None
    started_at: datetime | None = None
    done: bool = False
    dropped: bool = False


@dataclass
class _Run:
    scenario: ScenarioSeed
    started_at: datetime
    steps: list[_Step]


class Director:
    """Plays one scenario at a time on the cloud: starts its steps when due and clears them."""

    def __init__(self, cloud: Cloud, book: ScenarioBook) -> None:
        self._cloud = cloud
        self._book = book
        self._lock = threading.Lock()
        self._targets = {s.name: [self._check(s, step) for step in s.steps] for s in book.scenarios}
        self._run: _Run | None = None

    def scenarios(self) -> list[ScenarioSeed]:
        return list(self._book.scenarios)

    def start(self, name: str) -> dict[str, Any]:
        """Resets the cloud, starts the named scenario and adds the steps due now."""
        scenario = self._book.get(name)
        if scenario is None:
            raise UnknownScenario(name)
        with self._lock:
            self._cloud.reset()
            self._run = _Run(
                scenario,
                self._cloud.now(),
                [_Step(seed, target) for seed, target in zip(scenario.steps, self._targets[name])],
            )
            self._advance()
            return self._view(self._run)

    def advance(self) -> None:
        """Starts the steps now due and clears those past their `clear_after_sec`."""
        with self._lock:
            self._advance()

    def stop(self) -> None:
        """Ends the scenario and puts the cloud back to its seed."""
        with self._lock:
            self._run = None
            self._cloud.reset()

    def abandon(self) -> None:
        """Drops the steps still to come."""
        with self._lock:
            if self._run is None:
                return
            for step in self._run.steps:
                if step.fault_id is None:
                    step.dropped = True

    def active(self) -> dict[str, Any] | None:
        """The scenario playing, with each step's state, or None."""
        with self._lock:
            return None if self._run is None else self._view(self._run)

    def scenario_of(self, fault_id: str) -> str | None:
        """The name of the scenario that started this fault, if one did."""
        with self._lock:
            if self._run is None:
                return None
            if any(step.fault_id == fault_id for step in self._run.steps):
                return self._run.scenario.name
            return None

    # --- internals ---

    def _check(self, scenario: ScenarioSeed, step: StepSeed) -> str | None:
        """The step's target id, once the cloud has taken and removed its fault."""
        target = TARGETS[step.kind]
        where = f"scenario {scenario.name!r}, {step.kind} on {step.target!r}"
        if target is Target.API:
            if step.target is not None:
                raise ScenarioError(f"{where}: an API fault takes no target")
            target_id = None
        else:
            tables: dict[Target, dict[str, Any]] = {
                Target.SERVER: self._cloud.servers,
                Target.VOLUME: self._cloud.volumes,
                Target.NETWORK: self._cloud.networks,
                Target.HOST: self._cloud.hosts,
                Target.DOMAIN: self._cloud.domains,
            }
            ids = [i for i, row in tables[target].items() if row.name == step.target]
            if len(ids) != 1:
                found = "no" if not ids else "more than one"
                raise ScenarioError(f"{where}: {found} {target} has this name")
            target_id = ids[0]
        try:
            fault = self._cloud.add_fault(step.kind, target_id, step.params)
        except (Invalid, NotFound) as e:
            raise ScenarioError(f"{where}: {e}") from None
        self._cloud.remove_fault(fault.id)
        if step.change is not None:
            if target not in {Target.SERVER, Target.VOLUME, Target.NETWORK}:
                raise ScenarioError(f"{where}: only a server, volume or network takes a change")
            users = {u.name for u in self._cloud.users.values()}
            if step.change.user is not None and step.change.user not in users:
                raise ScenarioError(f"{where}: no user is named {step.change.user!r}")
        return target_id

    def _advance(self) -> None:
        if self._run is None:
            return
        now = self._cloud.now()
        for step in self._run.steps:
            if step.done or step.dropped:
                continue
            if step.fault_id is None:
                if now >= self._run.started_at + timedelta(seconds=step.seed.after_sec):
                    if (change := step.seed.change) is not None and step.target_id is not None:
                        self._cloud.record_change(
                            step.target_id,
                            change.action,
                            change.detail,
                            change.user,
                            new_request_id(),
                        )
                    fault = self._cloud.add_fault(step.seed.kind, step.target_id, step.seed.params)
                    step.fault_id, step.started_at = fault.id, fault.started_at
                continue
            clear = step.seed.clear_after_sec
            if (
                clear is not None
                and step.started_at is not None
                and now >= step.started_at + timedelta(seconds=clear)
            ):
                try:
                    self._cloud.remove_fault(step.fault_id)
                except NotFound:
                    pass
                step.done = True

    def _view(self, run: _Run) -> dict[str, Any]:
        steps = [
            {
                "kind": step.seed.kind.value,
                "target": step.seed.target,
                "target_id": step.target_id,
                "after_sec": step.seed.after_sec,
                "clear_after_sec": step.seed.clear_after_sec,
                "state": self._state(step),
                "fault_id": step.fault_id,
            }
            for step in run.steps
        ]
        return {
            "name": run.scenario.name,
            "title": run.scenario.title,
            "started_at": run.started_at.isoformat(),
            "steps": steps,
            "ended": all(s["state"] in {"cleared", "dropped"} for s in steps),
        }

    def _state(self, step: _Step) -> str:
        if step.fault_id is None:
            return "dropped" if step.dropped else "pending"
        return "active" if step.fault_id in self._cloud.faults else "cleared"
