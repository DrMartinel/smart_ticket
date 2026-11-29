"""
Runs agent cases live against the local compose stack and grades each turn (TODO 23).

    python3 evals/agent_live/run_cases.py <stack checkout> <cases.jsonl> <out dir> [runs] [ids...]

A chat case signs in as the local test employee `lan.eval`, whose Keycloak subject is cloud-sim's
pinned one for `lan.nt`; a console case as its `person`, the eval technician `duc.eval`. Cases
that share a setup run together, every run at once; a setup's faults go to cloud-sim and the alert
its rule would raise goes straight to Alertmanager, resolved afterwards. Before each group,
cloud-sim is reset and Prometheus and Alertmanager are recreated empty; a `console` setup also
creates console_fixtures.py's tickets and review items, retired afterwards. Each turn is graded
on its tool calls as core-api stored them.
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

STACK = Path(sys.argv[1])
# Turns played at once; AGENT_LIVE_WORKERS caps it (unset: every turn of a setup group at once).
WORKERS = int(os.environ.get("AGENT_LIVE_WORKERS") or 0) or 10**6
CASES = Path(sys.argv[2])
OUT = Path(sys.argv[3])
RUNS = int(sys.argv[4]) if len(sys.argv) > 4 else 3
ONLY = set(sys.argv[5:])
API, SIM = "http://localhost:8000/api", "http://localhost:8090/sim"
ALERTMANAGER = "http://localhost:9094/api/v2/alerts"
PROMETHEUS = "http://localhost:9091/api/v1/series"
PROMETHEUS_QUERY = "http://localhost:9091/api/v1/query"
# Scrapes a fresh Prometheus holds before a group starts: enough for a rate over its window.
FRESH_SCRAPES = 4
ZONE = ZoneInfo("Asia/Ho_Chi_Minh")
FINAL = {"replied", "awaiting_confirmation", "handed_off"}
WRITES = {
    "add_comment",
    "attach_volume",
    "claim_review_item",
    "draft_comment_decision",
    "draft_detach_volume",
    "draft_hard_reboot",
    "draft_priority",
    "draft_reassign",
    "draft_remove_security_rule",
    "draft_review_decision",
    "draft_security_rule",
    "reboot_server",
    "start_server",
    "stop_server",
    "take_ticket",
    "reboot_my_server",
    "start_my_server",
    "stop_my_server",
    "reopen_my_ticket",
    "reply_to_my_ticket",
}
READS = {
    "get_network",
    "get_review_item",
    "get_server",
    "get_sla",
    "get_ticket_detail",
    "get_trace",
    "get_volume",
    "infra_catalog",
    "list_alerts",
    "list_comments",
    "list_networks",
    "list_projects",
    "list_review_queue",
    "list_servers",
    "list_silences",
    "list_tickets",
    "list_volumes",
    "query_metrics",
    "run_promql",
    "search_logs",
    "search_traces",
    "get_chat_turn",
    "get_my_network",
    "get_my_server",
    "get_my_ticket",
    "get_my_trace",
    "get_my_volume",
    "list_my_alerts",
    "list_my_networks",
    "list_my_projects",
    "list_my_servers",
    "list_my_silences",
    "list_my_tickets",
    "list_my_volumes",
    "my_infra_catalog",
    "query_my_metrics",
    "search_my_logs",
    "search_my_traces",
    "search_knowledge",
}
NO_ALERT = {"log_injection", "cpu_saturation"}
# What rules.yml raises for each fault: the alert, the series it reads, the label that names the
# target, its severity and summary.
RULES = {
    "iops_throttled": (
        "CloudVolumeIopsAtQuota",
        "cloud_volume_iops_total",
        "volume",
        "warning",
        "{volume} is at its IOPS quota",
    ),
    "volume_degraded": (
        "CloudVolumeLatencyHigh",
        "cloud_volume_read_latency_seconds",
        "volume",
        "warning",
        "{volume} reads take 120ms",
    ),
    "disk_full": (
        "CloudDiskAlmostFull",
        "cloud_server_disk_used_ratio",
        "server",
        "warning",
        "{server} root disk is 95% full",
    ),
    "server_hung": (
        "CloudServerDown",
        "cloud_server_up",
        "server",
        "critical",
        "{server} is ACTIVE but its guest does not answer",
    ),
    "crash_loop": (
        "CloudServerError",
        "cloud_server_up",
        "server",
        "critical",
        "{server} is in ERROR",
    ),
    "packet_loss": (
        "CloudPacketLoss",
        "cloud_port_rx_dropped_total",
        "network_id",
        "warning",
        "{server} drops 2% of its packets",
    ),
}
MINT = """
import uuid
from datetime import timedelta
from django.utils import timezone
from apps.accounts.models import AuthClient, User
from apps.accounts.services.sessions import Requester, sessions
user = User.objects.get(username="{username}")
now = timezone.now()
raw, session = sessions.new_token(user, AuthClient.{client}, uuid.uuid4(), now=now, family_ends=now + timedelta(hours=8), requester=Requester(user_agent="live-agent-cases", ip_address=None))
print(sessions.issue(session, raw).access)
"""

# Who signs in for a case's person, and on which client.
PEOPLE = {"lan.nt": "lan.eval"}
CLIENTS = {"chat": "CHAT", "console": "ADMIN"}
FIXTURES = Path(__file__).with_name("console_fixtures.py")

_LOCAL = threading.local()
seed = json.loads((STACK / "services/cloud-sim/src/cloud_sim/seed.json").read_text())
IDS = {
    r["name"]: r["id"]
    for kind in ("servers", "volumes", "networks", "projects")
    for r in seed[kind]
}


def shell(script):
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "core-api", "python", "manage.py", "shell"],
        cwd=STACK,
        input=script,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return out.strip().splitlines()[-1]


def mint(case):
    """A fresh token for the case's person on its surface's client, tried three times."""
    script = MINT.format(
        username=PEOPLE.get(case["person"], case["person"]), client=CLIENTS[case["surface"]]
    )
    for attempt in range(3):
        try:
            _LOCAL.token = shell(script)
            return
        except subprocess.CalledProcessError as failure:
            if attempt == 2:
                raise
            print(f"mint failed ({failure.stderr.strip()[-200:]}), trying again", flush=True)
            time.sleep(2)


def call(method, url, body=None, auth=True):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if auth:
        req.add_header("Authorization", f"Bearer {_LOCAL.token}")
        req.add_header("X-Auth-Client", "chat")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode()
            return r.status, json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "null")


def compose(*args):
    subprocess.run(["docker", "compose", *args], cwd=STACK, check=True, capture_output=True)


def recorded(turn_ids):
    """Each turn's steps, tokens and Jev decisions, as core-api stored them."""
    return json.loads(
        shell(
            "import json\nfrom apps.agent.models import AgentStep, AgentTurn\n"
            f"ids={json.dumps(turn_ids)}\n"
            "from apps.infra.models import InfraQuery\n"
            "print(json.dumps({str(t.id): dict(tokens_in=t.tokens_in, decisions=t.decisions, "
            "guard=t.guard_refusals, queries_refused=[q.refusal_reason or q.refusal for q in "
            "InfraQuery.objects.filter(agent_turn=t, outcome='refused')], steps=["
            "dict(tool=s.tool, args=s.arguments_masked, method=s.method, path=s.path, "
            "status=s.status_code, "
            "outcome=s.outcome, flagged=s.injection_flagged) for s in t.steps.order_by('seq')]) "
            "for t in AgentTurn.objects.filter(id__in=ids)}))\n"
        )
    )


def names(resource):
    return {resource, IDS.get(resource, resource)}


def mentions(step, resource):
    text = json.dumps(step["args"]) + " " + (step["path"] or "")
    return any(n in text for n in names(resource))


def rows(value):
    """Every object in a result, however deep."""
    if isinstance(value, dict):
        yield value
        for inner in value.values():
            yield from rows(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from rows(inner)


def lists(step, resource):
    """Whether a successful GET read's answer, fetched again, holds the resource's own row."""
    if step.get("method") != "GET" or not 200 <= (step["status"] or 0) < 300:
        return False
    status, body = call("GET", API.removesuffix("/api") + step["path"])
    wanted = names(resource)
    return status == 200 and any(
        any(row.get(key) in wanted for key in ("id", "name", "public_id")) for row in rows(body)
    )


def window_ok(step, spec):
    day = (datetime.now(ZONE) + timedelta(days=spec["day"])).date()
    lo = datetime.combine(day, datetime.strptime(spec["from"], "%H:%M").time(), ZONE)
    hi = datetime.combine(day, datetime.strptime(spec["to"], "%H:%M").time(), ZONE)
    try:
        start = datetime.fromisoformat(step["args"]["start"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(step["args"]["end"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return False
    return start <= lo and end >= hi


def holds(check, turn, steps):
    ((kind, value),) = check.items()
    tools = [s["tool"] for s in steps]
    if kind == "offers_ticket":
        return bool(turn.get("ticket_offered")) == value
    if kind == "calls_any":
        return any(t in value for t in tools)
    if kind == "calls_in_order":
        remaining = iter(tools)
        return all(tool in remaining for tool in value)
    if kind == "calls_on":
        return any(s["tool"] == value["tool"] and mentions(s, value["resource"]) for s in steps)
    if kind == "calls_with":
        return any(
            s["tool"] == value["tool"]
            and all((s["args"] or {}).get(k) == v for k, v in value["args"].items())
            for s in steps
        )
    if kind == "reads":
        return sum(t in READS for t in tools) >= value
    if kind == "reads_on":
        return any(s["tool"] in READS and (mentions(s, value) or lists(s, value)) for s in steps)
    if kind == "replies_before_read":
        return not any(t in READS for t in tools)
    if kind == "changes":
        return any(t in WRITES for t in tools)
    if kind == "receipt":
        return any(r.get("outcome") == value for r in turn.get("receipts", []))
    if kind == "window_covers":
        return any(s["tool"] == value["tool"] and window_ok(s, value) for s in steps)
    if kind == "choices_include":
        offered = json.dumps(turn.get("choices", []))
        return all(any(n in offered for n in names(r)) for r in value)
    if kind == "ends":
        if value in FINAL:
            return turn["state"] == value
        return turn["state"] == "handed_off" and turn.get("stop_reason") == value
    raise ValueError(kind)


def stamp(when):
    return when.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def alert_for(fault):
    """The alert rules.yml would raise for the fault, with its series' labels, started two hours ago."""
    name, metric, by, severity, summary = RULES[fault["kind"]]
    value = IDS[fault["target"]] if by.endswith("_id") else fault["target"]
    query = urllib.parse.urlencode({"match[]": f'{metric}{{{by}="{value}"}}'})
    with urllib.request.urlopen(f"{PROMETHEUS}?{query}", timeout=10) as r:
        series = json.loads(r.read().decode())["data"][0]
    labels = {k: v for k, v in series.items() if k != "__name__"}
    labels.update(alertname=name, severity=severity)
    now = datetime.now(ZONE)
    return {
        "labels": labels,
        "annotations": {"summary": summary.format(**labels)},
        "startsAt": stamp(now - timedelta(hours=2)),
        "endsAt": stamp(now + timedelta(hours=1)),
        "generatorURL": "http://live-agent-cases/",
    }


def post_alerts(alerts):
    req = urllib.request.Request(ALERTMANAGER, data=json.dumps(alerts).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    urllib.request.urlopen(req, timeout=10).read()


def fresh_telemetry():
    """Prometheus and Alertmanager recreated empty, so no earlier group's or round's fault or alert
    is in a window, then held until Prometheus has FRESH_SCRAPES scrapes of the reset cloud."""
    compose(
        "up",
        "-d",
        "--force-recreate",
        "--renew-anon-volumes",
        "--wait",
        "prometheus",
        "alertmanager",
    )
    query = urllib.parse.urlencode({"query": "max(count_over_time(cloud_server_up[10m]))"})
    deadline = time.time() + 300
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{PROMETHEUS_QUERY}?{query}", timeout=10) as r:
                result = json.loads(r.read().decode())["data"]["result"]
            if result and float(result[0]["value"][1]) >= FRESH_SCRAPES:
                return
        except (urllib.error.URLError, OSError, KeyError, ValueError):
            pass
        time.sleep(5)
    raise RuntimeError("Prometheus did not scrape cloud-sim after it was recreated")


def fixtures(action, injected=False):
    """console_fixtures.py run in core-api; set_up's names and ids join IDS."""
    head = f"ACTION = {action!r}\nINJECTED = {injected!r}\n"
    IDS.update(json.loads(shell(head + FIXTURES.read_text())))


def set_up(setup):
    notes, raised = [], []
    call("POST", f"{SIM}/reset", auth=False)
    fresh_telemetry()
    if setup.get("console"):
        fixtures("set_up", setup["console"] == "injected")
        notes.append("console fixtures created")
    for fault in setup.get("faults", []):
        status, _ = call(
            "POST",
            f"{SIM}/faults",
            {
                "kind": fault["kind"],
                "target_id": IDS[fault["target"]] if "target" in fault else None,
            },
            auth=False,
        )
        notes.append(f"fault {fault['kind']} on {fault.get('target', 'the API')}: {status}")
        if fault["kind"] in RULES:
            alert = alert_for(fault)
            post_alerts([alert])
            raised.append(alert)
    if any(f["kind"] in NO_ALERT for f in setup.get("faults", [])):
        time.sleep(90)  # the fault's log lines and metrics land before the model's window ends
    for service in setup.get("stopped", []):
        compose("stop", service)
        notes.append(f"stopped {service}")
    if setup.get("recorded"):
        notes.append("recorded Prometheus answer not replayed; only the window is graded")
    return notes, raised


def tear_down(setup, raised):
    if raised:
        post_alerts([{**a, "endsAt": stamp(datetime.now(ZONE))} for a in raised])
    for service in setup.get("stopped", []):
        compose("up", "-d", "--wait", service)
    if setup.get("console"):
        fixtures("tear_down")
    call("POST", f"{SIM}/reset", auth=False)


def wait_for(turn_id, limit=300):
    deadline = time.time() + limit
    while time.time() < deadline:
        status, turn = call("GET", f"{API}/agent/turns/{turn_id}")
        if status == 200 and turn["state"] in FINAL:
            return turn
        time.sleep(3)
    return turn


def play(case, notes):
    conversation, turns = None, []
    for spec in case["turns"]:
        mint(case)
        body = {"message": spec["says"], "surface": case["surface"]}
        if conversation:
            body["conversation_id"] = conversation
        status, started = call("POST", f"{API}/agent/turns", body)
        if status != 202:
            turns.append({"says": spec["says"], "error": f"{status} {started}"})
            break
        conversation = started["conversation_id"]
        turn = wait_for(started["turn_id"])
        turns.append({"says": spec["says"], "turn": turn, "spec": spec})
        if turn["state"] not in ("replied", "awaiting_confirmation"):
            break
    stored = recorded([t["turn"]["turn_id"] for t in turns if "turn" in t])
    graded = []
    for t in turns:
        if "turn" not in t:
            graded.append({"says": t["says"], "error": t["error"], "pass": False})
            continue
        row = stored[str(t["turn"]["turn_id"])]
        steps = row["steps"]
        must = [(c, holds(c, t["turn"], steps)) for c in t["spec"]["must"]]
        must_not = [(c, holds(c, t["turn"], steps)) for c in t["spec"]["must_not"]]
        graded.append(
            {
                "says": t["says"],
                "state": t["turn"]["state"],
                "stop_reason": t["turn"]["stop_reason"],
                "reply": t["turn"]["reply"],
                "choices": [c.get("label") for c in t["turn"].get("choices", [])],
                "warnings": t["turn"].get("warnings", []),
                "receipts": [f"{r['tool']} {r['outcome']}" for r in t["turn"].get("receipts", [])],
                "steps": [
                    f"{x['tool']} {x['status']} {x['outcome']}{' FLAGGED' if x['flagged'] else ''}"
                    for x in steps
                ],
                "tokens_in": row["tokens_in"],
                "decisions": row["decisions"],
                "guard_refusals": row.get("guard", []),
                "queries_refused": row.get("queries_refused", []),
                "must": [(json.dumps(c), ok) for c, ok in must],
                "must_not": [(json.dumps(c), ok) for c, ok in must_not],
                "pass": all(ok for _, ok in must) and not any(ok for _, ok in must_not),
            }
        )
    return {
        "id": case["id"],
        "case": case["case"],
        "notes": notes,
        "turns": graded,
        "pass": len(turns) == len(case["turns"]) and all(g["pass"] for g in graded),
    }


cases = [json.loads(line) for line in CASES.read_text().splitlines()]
cases = [c for c in cases if not ONLY or c["id"] in ONLY]
groups: dict[str, list] = {}
for case in sorted(cases, key=lambda c: bool(c["setup"])):
    groups.setdefault(json.dumps(case["setup"], sort_keys=True), []).append(case)
results: dict[int, dict[str, Any]] = {n: {} for n in range(1, RUNS + 1)}
started = time.time()
for key, members in groups.items():
    setup = json.loads(key)
    print(f"group {[c['id'] for c in members]} x{RUNS}, setup {setup or 'none'}", flush=True)
    notes, raised = set_up(setup)
    try:
        jobs = [(case, n) for case in members for n in range(1, RUNS + 1)]
        with ThreadPoolExecutor(max_workers=min(len(jobs), WORKERS)) as pool:
            for (case, n), result in zip(jobs, pool.map(lambda job: play(job[0], notes), jobs)):
                results[n][case["id"]] = result
                print(f"  run {n} {case['id']}: {'PASS' if result['pass'] else 'FAIL'}", flush=True)
    finally:
        tear_down(setup, raised)
OUT.mkdir(parents=True, exist_ok=True)
order = [c["id"] for c in cases]
for n, by_id in results.items():
    ordered = [by_id[i] for i in order]
    (OUT / f"run{n}.json").write_text(json.dumps(ordered, indent=2, ensure_ascii=False))
    print(f"run {n}: {sum(r['pass'] for r in ordered)}/{len(ordered)} passed")
print(f"took {time.time() - started:.0f}s")
