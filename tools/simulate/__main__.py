"""Runs weeks of simulated work at a cloud vendor against the local stack: `uv run python -m tools.simulate`."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import random
import signal
import sys
import subprocess
import time
from pathlib import Path

from . import coverage
from .client import CallLog, Endpoints
from .company import Company
from .idp import Directory
from .schedule import plan
from .voice import Voice
from .world import World

ROOT = Path(__file__).resolve().parents[2]


def dotenv(path: Path) -> dict[str, str]:
    """The root .env's values; real environment variables win."""
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
    return {**values, **{k: v for k, v in os.environ.items() if v}}


def shift(since: dt.datetime, days: int, how: str) -> str:
    """Moves what the day wrote back by `days`, with core-api's shift_sim_time."""
    args = ["shift_sim_time", "--since", since.isoformat(), "--days", str(days), "--yes"]
    if how == "docker":
        cmd = ["docker", "compose", "exec", "-T", "core-api", "python", "manage.py", *args]
    else:
        cmd = ["uv", "run", "python", "services/core-api/manage.py", *args]
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.development"}
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"shift_sim_time failed: {done.stderr.strip()[-500:]}")
    return done.stdout.strip().splitlines()[-1] if done.stdout.strip() else ""


def report(world: World, out: Path, started: float, days: int) -> None:
    rows = world.log.rows
    voice = world.voice
    lines = [
        f"# Simulated {days} day{'s' * (days > 1)}, run {time.strftime('%Y-%m-%d %H:%M', time.localtime(started))}",
        "",
        f"{len(rows)} API calls by {len({r['persona'] for r in rows})} people in "
        f"{round((time.time() - started) / 60, 1)} min; {sum(1 for r in rows if r['error'])} refused or failed.",
        f"Voice: {voice.written} written, {len(voice.cache)} cached, {voice.fell_back} scripted ({voice.reasons or 'none'}).",
        "",
        "## Coverage",
        "",
        *coverage.report((r["method"], r["path"]) for r in rows),
        "",
        "## Tickets",
        "",
        "| Day | Request | Who | Channel | Ticket | Branch | Reason |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in world.raised.values():
        if not r.key.startswith("_"):
            lines.append(
                f"| {r.day} | {r.key} | {r.who} | {r.channel} | {r.public_id} | {r.branch or '—'} | {r.reason or '—'} |"
            )
    lines += ["", "## Findings", ""]
    grouped: dict[tuple[str, str], list[str]] = {}
    for f in world.findings:
        grouped.setdefault((f.action, f.detail[:300]), []).append(f"{f.persona}@D{f.day}")
    lines += [
        f"- {action} ×{len(who)} ({', '.join(sorted(set(who))[:6])}): `{detail}`"
        for (action, detail), who in grouped.items()
    ] or ["None."]
    lines += ["", "## Actions", ""]
    lines += [f"- {what}: {n}" for what, n in sorted(world.counts.items())]
    lines += ["", "## Story", "", "```", *world.story, "```", ""]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=14, help="days to simulate, ending today")
    parser.add_argument("--scale", choices=["smoke", "normal"], default="normal")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--think",
        type=float,
        default=1.0,
        help="seconds of think time between actions (0 for none)",
    )
    parser.add_argument(
        "--shift",
        choices=["docker", "local", "none"],
        default="docker",
        help="how to run shift_sim_time between days",
    )
    parser.add_argument(
        "--from-day", type=int, default=1, help="start at this day; earlier days are already in"
    )
    parser.add_argument("--no-voice", action="store_true", help="use the scripted text only")
    parser.add_argument("--out", type=Path, default=ROOT / "tools" / "simulate" / "runs")
    args = parser.parse_args()

    env = dotenv(ROOT / ".env")
    ends = Endpoints(
        api=env.get("SIM_API_URL", "http://localhost:8000"),
        admin_origin=env.get("SIM_ADMIN_ORIGIN", "http://localhost:3000"),
        chat_origin=env.get("SIM_CHAT_ORIGIN", "http://localhost:3001"),
    )
    voice = Voice(
        "" if args.no_voice else env.get("CLOUD_API_KEY", ""),
        env.get("CLOUD_BASE_URL", "https://api.deepseek.com"),
        env.get("CLOUD_MODEL", "deepseek-flash"),
        ROOT / "tools" / "simulate" / "runs" / "voice-cache.json",
    )
    started = time.time()
    out = args.out / time.strftime("%Y%m%d-%H%M%S", time.localtime(started))
    out.mkdir(parents=True, exist_ok=True)
    world = World(
        ends,
        CallLog(str(out / "calls.jsonl")),
        random.Random(args.seed),
        args.think,
        voice,
        env.get("SIM_CLOUD_URL", "http://localhost:8090"),
    )
    directory = None
    if env.get("KEYCLOAK_BOOTSTRAP_ADMIN_USERNAME") and env.get(
        "KEYCLOAK_BOOTSTRAP_ADMIN_PASSWORD"
    ):
        directory = Directory(
            env.get("OIDC_SERVER_URL", "http://localhost:8081"),
            "smart-ticket",
            env["KEYCLOAK_BOOTSTRAP_ADMIN_USERNAME"],
            env["KEYCLOAK_BOOTSTRAP_ADMIN_PASSWORD"],
        )
    company = Company(world, directory)
    days = [d for d in plan(args.days, dt.date.today(), args.scale) if d.number >= args.from_day]
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        for day in days:
            since = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=5)
            try:
                company.run_day(day)
            finally:
                back = args.days - day.number
                if back and args.shift != "none":
                    world.tell(
                        f"shifting day {day.number} back {back} days: {shift(since, back, args.shift)}"
                    )
    finally:
        report(world, out, started, args.days)
        print(f"\nReport: {out / 'report.md'}")


if __name__ == "__main__":
    main()
