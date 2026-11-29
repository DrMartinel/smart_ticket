"""Pure formatting and numeric observation helpers for an agent turn's live trace."""

from __future__ import annotations

from collections.abc import Sequence
import math
import re
from typing import Any

from apps.accounts.models import Language

# Plain identifier shape allowed in a step's `resource` (matches ai-engine's plain cloud names).
_PLAIN_RESOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

# Safe resource id segments for single-resource routes; never includes URL paths or query text.
_RESOURCE_PATTERNS = (
    re.compile(r"^/api/(?:requester/)?tickets/([A-Za-z0-9][A-Za-z0-9-]{0,63})(?:/|$)"),
    re.compile(
        r"^/api/(?:requester/)?infra/(?:servers|volumes|networks)/([A-Za-z0-9][A-Za-z0-9._-]{0,63})(?:/|$)"
    ),
    re.compile(r"^/api/(?:requester/)?infra/traces/([A-Za-z0-9][A-Za-z0-9._-]{0,63})$"),
)

# Tools that act on a single named resource (rather than listing or searching).
_SINGLE_RESOURCE_TOOLS = frozenset(
    {
        "get_my_ticket",
        "reply_to_my_ticket",
        "reopen_my_ticket",
        "get_ticket_detail",
        "list_comments",
        "get_sla",
        "take_ticket",
        "add_comment",
        "draft_reassign",
        "draft_priority",
        "get_my_server",
        "get_server",
        "reboot_my_server",
        "reboot_server",
        "draft_hard_reboot",
        "start_my_server",
        "start_server",
        "stop_my_server",
        "stop_server",
        "get_my_volume",
        "get_volume",
        "attach_volume",
        "draft_detach_volume",
        "get_my_network",
        "get_network",
        "get_my_trace",
        "get_trace",
    }
)

# Human-readable labels per tool in each supported language.
_TOOL_LABELS: dict[str, dict[Language, str]] = {
    "search_knowledge": {
        Language.EN: "Reading knowledge base",
        Language.VI: "Tìm kiếm kho tri thức",
    },
    "list_my_tickets": {
        Language.EN: "Checking your tickets",
        Language.VI: "Kiểm tra danh sách phiếu",
    },
    "get_my_ticket": {
        Language.EN: "Reading ticket",
        Language.VI: "Đọc phiếu hỗ trợ",
    },
    "reply_to_my_ticket": {
        Language.EN: "Preparing ticket reply",
        Language.VI: "Soạn phản hồi phiếu",
    },
    "reopen_my_ticket": {
        Language.EN: "Preparing ticket reopen",
        Language.VI: "Chuẩn bị mở lại phiếu",
    },
    "my_infra_catalog": {
        Language.EN: "Reading metric catalog",
        Language.VI: "Đọc danh mục chỉ số",
    },
    "infra_catalog": {
        Language.EN: "Reading metric catalog",
        Language.VI: "Đọc danh mục chỉ số",
    },
    "list_my_projects": {
        Language.EN: "Listing projects",
        Language.VI: "Liệt kê dự án",
    },
    "list_projects": {
        Language.EN: "Listing projects",
        Language.VI: "Liệt kê dự án",
    },
    "list_my_servers": {
        Language.EN: "Listing servers",
        Language.VI: "Liệt kê máy chủ",
    },
    "list_servers": {
        Language.EN: "Listing servers",
        Language.VI: "Liệt kê máy chủ",
    },
    "get_my_server": {
        Language.EN: "Checking server",
        Language.VI: "Kiểm tra máy chủ",
    },
    "get_server": {
        Language.EN: "Checking server",
        Language.VI: "Kiểm tra máy chủ",
    },
    "list_my_volumes": {
        Language.EN: "Listing volumes",
        Language.VI: "Liệt kê ổ đĩa",
    },
    "list_volumes": {
        Language.EN: "Listing volumes",
        Language.VI: "Liệt kê ổ đĩa",
    },
    "get_my_volume": {
        Language.EN: "Checking volume",
        Language.VI: "Kiểm tra ổ đĩa",
    },
    "get_volume": {
        Language.EN: "Checking volume",
        Language.VI: "Kiểm tra ổ đĩa",
    },
    "list_my_networks": {
        Language.EN: "Listing networks",
        Language.VI: "Liệt kê mạng",
    },
    "list_networks": {
        Language.EN: "Listing networks",
        Language.VI: "Liệt kê mạng",
    },
    "get_my_network": {
        Language.EN: "Checking network",
        Language.VI: "Kiểm tra mạng",
    },
    "get_network": {
        Language.EN: "Checking network",
        Language.VI: "Kiểm tra mạng",
    },
    "list_my_alerts": {
        Language.EN: "Checking alerts",
        Language.VI: "Kiểm tra cảnh báo",
    },
    "list_alerts": {
        Language.EN: "Checking alerts",
        Language.VI: "Kiểm tra cảnh báo",
    },
    "list_my_silences": {
        Language.EN: "Checking silences",
        Language.VI: "Kiểm tra cảnh báo tạm tắt",
    },
    "list_silences": {
        Language.EN: "Checking silences",
        Language.VI: "Kiểm tra cảnh báo tạm tắt",
    },
    "query_my_metrics": {
        Language.EN: "Reading metrics",
        Language.VI: "Đọc chỉ số",
    },
    "query_metrics": {
        Language.EN: "Reading metrics",
        Language.VI: "Đọc chỉ số",
    },
    "run_promql": {
        Language.EN: "Reading metrics",
        Language.VI: "Đọc chỉ số",
    },
    "search_my_logs": {
        Language.EN: "Searching logs",
        Language.VI: "Tìm nhật ký",
    },
    "search_logs": {
        Language.EN: "Searching logs",
        Language.VI: "Tìm nhật ký",
    },
    "search_my_traces": {
        Language.EN: "Searching traces",
        Language.VI: "Tìm dấu vết",
    },
    "search_traces": {
        Language.EN: "Searching traces",
        Language.VI: "Tìm dấu vết",
    },
    "get_my_trace": {
        Language.EN: "Reading trace",
        Language.VI: "Đọc dấu vết",
    },
    "get_trace": {
        Language.EN: "Reading trace",
        Language.VI: "Đọc dấu vết",
    },
    "reboot_my_server": {
        Language.EN: "Preparing server reboot",
        Language.VI: "Chuẩn bị khởi động lại máy chủ",
    },
    "reboot_server": {
        Language.EN: "Preparing server reboot",
        Language.VI: "Chuẩn bị khởi động lại máy chủ",
    },
    "draft_hard_reboot": {
        Language.EN: "Drafting hard reboot",
        Language.VI: "Tạo nháp khởi động cứng",
    },
    "start_my_server": {
        Language.EN: "Preparing server start",
        Language.VI: "Chuẩn bị bật máy chủ",
    },
    "start_server": {
        Language.EN: "Preparing server start",
        Language.VI: "Chuẩn bị bật máy chủ",
    },
    "stop_my_server": {
        Language.EN: "Preparing server stop",
        Language.VI: "Chuẩn bị tắt máy chủ",
    },
    "stop_server": {
        Language.EN: "Preparing server stop",
        Language.VI: "Chuẩn bị tắt máy chủ",
    },
    "attach_volume": {
        Language.EN: "Preparing volume attach",
        Language.VI: "Chuẩn bị gắn ổ đĩa",
    },
    "draft_detach_volume": {
        Language.EN: "Drafting volume detach",
        Language.VI: "Tạo nháp tháo ổ đĩa",
    },
    "draft_security_rule": {
        Language.EN: "Drafting security rule",
        Language.VI: "Tạo nháp quy tắc bảo mật",
    },
    "draft_remove_security_rule": {
        Language.EN: "Drafting security rule removal",
        Language.VI: "Tạo nháp xóa quy tắc bảo mật",
    },
    "list_tickets": {
        Language.EN: "Listing tickets",
        Language.VI: "Liệt kê phiếu hỗ trợ",
    },
    "get_ticket_detail": {
        Language.EN: "Reading ticket",
        Language.VI: "Đọc chi tiết phiếu",
    },
    "list_comments": {
        Language.EN: "Reading comments",
        Language.VI: "Đọc bình luận phiếu",
    },
    "get_sla": {
        Language.EN: "Checking SLA",
        Language.VI: "Kiểm tra SLA",
    },
    "list_categories": {
        Language.EN: "Listing categories",
        Language.VI: "Liệt kê danh mục",
    },
    "take_ticket": {
        Language.EN: "Preparing to take ticket",
        Language.VI: "Chuẩn bị nhận phiếu",
    },
    "add_comment": {
        Language.EN: "Preparing comment",
        Language.VI: "Chuẩn bị bình luận",
    },
    "list_review_queue": {
        Language.EN: "Checking review queue",
        Language.VI: "Kiểm tra hàng chờ duyệt",
    },
    "get_review_item": {
        Language.EN: "Reading review item",
        Language.VI: "Đọc mục cần duyệt",
    },
    "claim_review_item": {
        Language.EN: "Preparing to claim review",
        Language.VI: "Chuẩn bị nhận duyệt",
    },
    "draft_review_decision": {
        Language.EN: "Drafting review decision",
        Language.VI: "Tạo nháp quyết định duyệt",
    },
    "draft_comment_decision": {
        Language.EN: "Drafting comment decision",
        Language.VI: "Tạo nháp quyết định bình luận",
    },
    "draft_reassign": {
        Language.EN: "Drafting reassignment",
        Language.VI: "Tạo nháp chuyển phiếu",
    },
    "draft_priority": {
        Language.EN: "Drafting priority change",
        Language.VI: "Tạo nháp đổi mức ưu tiên",
    },
}

_LIST_NOUNS: dict[str, tuple[str, str]] = {
    "list_my_projects": ("project", "projects"),
    "list_projects": ("project", "projects"),
    "list_my_servers": ("server", "servers"),
    "list_servers": ("server", "servers"),
    "list_my_volumes": ("volume", "volumes"),
    "list_volumes": ("volume", "volumes"),
    "list_my_networks": ("network", "networks"),
    "list_networks": ("network", "networks"),
    "list_my_alerts": ("alert", "alerts"),
    "list_alerts": ("alert", "alerts"),
    "list_my_silences": ("silence", "silences"),
    "list_silences": ("silence", "silences"),
    "list_categories": ("category", "categories"),
    "list_comments": ("comment", "comments"),
    "list_review_queue": ("review item", "review items"),
    "list_tickets": ("ticket", "tickets"),
}

_ERROR_LEVELS = frozenset({"error", "fatal", "critical", "err"})


def tool_label(tool: str, language: Language) -> str:
    """Human-readable label for `tool` in `language`."""
    found = _TOOL_LABELS.get(tool)
    if found is not None:
        return found[language]
    if not tool:
        return "Đang xử lý" if language is Language.VI else "Working"
    return tool.replace("_", " ").capitalize()


def trace_summary(running: bool, steps: Sequence[Any], language: Language) -> str:
    """One-line summary for the collapsed trace header."""
    if running and steps:
        last = steps[-1]
        action = tool_label(last.tool, language).lower()
        if language is Language.VI:
            return f"Đang xử lý · bước {last.seq} · {action}"
        return f"Working · step {last.seq} · {action}"
    if running:
        return "Đang xử lý" if language is Language.VI else "Working"
    if not steps:
        return "Chưa chạy bước nào" if language is Language.VI else "No steps taken"
    if language is Language.VI:
        return f"Đã kiểm tra {len(steps)} bước"
    return f"Checked {_plural(len(steps), 'step', 'steps')}"


def plain_resource(candidate: Any) -> str:
    """`candidate` when it is a plain identifier safe to show in a trace, else empty."""
    if isinstance(candidate, str) and _PLAIN_RESOURCE.fullmatch(candidate):
        return candidate
    return ""


def extract_resource(tool: str, path: str, value: Any = None) -> str:
    """Short plain identifier of the single resource `tool` acted on; empty for listings/queries."""
    if tool not in _SINGLE_RESOURCE_TOOLS:
        return ""
    if value is not None:
        for attr in ("public_id", "target_name"):
            plain = plain_resource(getattr(value, attr, None))
            if plain:
                return plain
        if hasattr(value, "project_id"):
            plain = plain_resource(getattr(value, "name", None))
            if plain:
                return plain
    for pattern in _RESOURCE_PATTERNS:
        match = pattern.match(path)
        if match:
            return match.group(1)
    return ""


def extract_observation(tool: str, value: Any) -> tuple[int | None, str]:
    """`(rows, finding)` from a tool handler's return value. `finding` is built strictly from
    numbers and fixed count nouns — never log messages, model output, or free text."""
    if value is None:
        return None, ""

    # MetricAnswer: series + numeric sample points only.
    series = getattr(value, "series", None)
    if isinstance(series, list) and hasattr(value, "query_id"):
        rows = len(series)
        all_vals: list[float] = []
        latest_vals: list[float] = []
        for s in series:
            points = getattr(s, "points", None) or []
            numeric = [
                float(v)
                for _t, v in points
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            ]
            if numeric:
                all_vals.extend(numeric)
                latest_vals.append(numeric[-1])
        if not all_vals:
            return rows, _plural(rows, "series", "series")
        peak = max(all_vals)
        latest = latest_vals[0] if len(latest_vals) == 1 else max(latest_vals)
        if len(series) == 1:
            if math.isclose(latest, peak, rel_tol=1e-6, abs_tol=1e-9):
                return rows, f"latest {_fmt_number(latest)}"
            return rows, f"latest {_fmt_number(latest)}, peak {_fmt_number(peak)}"
        return rows, f"{rows} series · peak {_fmt_number(peak)}"

    # LogAnswer: line counts and error count only; never read line.message or any text field.
    lines = getattr(value, "lines", None)
    total = getattr(value, "total", None)
    if isinstance(lines, list) and isinstance(total, int) and hasattr(value, "query_id"):
        rows = len(lines)
        errors = sum(
            1
            for line in lines
            if isinstance(getattr(line, "level", None), str) and line.level.lower() in _ERROR_LEVELS
        )
        parts = [_plural(total, "line", "lines")]
        if errors:
            parts.append(_plural(errors, "error", "errors"))
        if total > rows:
            parts.append(f"{rows} shown")
        return rows, ", ".join(parts)

    # TraceAnswer: span count, error count, max duration_ms only; never span names/attributes.
    spans = getattr(value, "spans", None)
    if isinstance(spans, list) and hasattr(value, "query_id"):
        rows = len(spans)
        if rows == 0:
            return 0, "0 spans"
        errors = sum(
            1
            for span in spans
            if isinstance(getattr(span, "outcome", None), str) and span.outcome.lower() == "error"
        )
        durations = [
            float(d)
            for span in spans
            if isinstance((d := getattr(span, "duration_ms", None)), (int, float))
            and not isinstance(d, bool)
            and math.isfinite(d)
        ]
        parts = [_plural(rows, "span", "spans")]
        if errors:
            parts.append(_plural(errors, "error", "errors"))
        if durations:
            parts.append(f"max {_fmt_number(max(durations))} ms")
        return rows, ", ".join(parts)

    # RequesterTicketList: open + recent counts.
    open_list = getattr(value, "open", None)
    recent_list = getattr(value, "recent", None)
    if isinstance(open_list, list) and isinstance(recent_list, list):
        rows = len(open_list) + len(recent_list)
        return rows, f"{len(open_list)} open, {len(recent_list)} recent"

    # RequesterTicketOut: reply count only.
    thread = getattr(value, "thread", None)
    if isinstance(thread, list) and hasattr(value, "public_id"):
        return None, _plural(len(thread), "reply", "replies")

    # Server: numeric specs only.
    if hasattr(value, "vcpus") and hasattr(value, "ram_mb") and hasattr(value, "volume_ids"):
        vcpus = value.vcpus
        ram_mb = value.ram_mb
        vols = len(value.volume_ids or [])
        if isinstance(vcpus, int) and isinstance(ram_mb, int):
            return None, f"{vcpus} vCPU, {ram_mb} MB, {_plural(vols, 'volume', 'volumes')}"

    # Volume: numeric specs only.
    if hasattr(value, "size_gb") and hasattr(value, "attachments"):
        size_gb = value.size_gb
        attached = len(value.attachments or [])
        if isinstance(size_gb, int):
            return None, f"{size_gb} GB, {_plural(attached, 'attachment', 'attachments')}"

    # Network detail: numeric counts only.
    if hasattr(value, "subnets") and hasattr(value, "ports"):
        subnets = getattr(value, "subnets", None)
        ports = getattr(value, "ports", None)
        if isinstance(subnets, list) and isinstance(ports, list):
            return (
                None,
                f"{_plural(len(subnets), 'subnet', 'subnets')}, {_plural(len(ports), 'port', 'ports')}",
            )

    # KB search results: hit count + top score %.
    if tool == "search_knowledge" and isinstance(value, list):
        rows = len(value)
        if rows == 0:
            return 0, "0 articles"
        scores = [
            float(s)
            for hit in value
            if isinstance((s := getattr(hit, "score", None)), (int, float))
            and not isinstance(s, bool)
            and math.isfinite(s)
        ]
        if scores:
            return rows, f"{_plural(rows, 'article', 'articles')}, top {round(max(scores) * 100)}%"
        return rows, _plural(rows, "article", "articles")

    # Alerts listing: total + firing count.
    if tool in ("list_alerts", "list_my_alerts") and isinstance(value, list):
        rows = len(value)
        firing = sum(
            1
            for alert in value
            if isinstance(getattr(alert, "state", None), str) and alert.state.lower() == "firing"
        )
        if firing:
            return rows, f"{_plural(rows, 'alert', 'alerts')}, {firing} firing"
        return rows, _plural(rows, "alert", "alerts")

    # Paginated objects (.items + optional .total).
    items = getattr(value, "items", None)
    if isinstance(items, list):
        rows = len(items)
        shown_total = total if isinstance(total, int) else rows
        singular, plural = _LIST_NOUNS.get(tool, ("item", "items"))
        return rows, _plural(shown_total, singular, plural)

    # Generic list return (servers, volumes, networks, projects, comments, categories, review queue).
    if isinstance(value, list):
        rows = len(value)
        singular, plural = _LIST_NOUNS.get(tool, ("item", "items"))
        return rows, _plural(rows, singular, plural)

    return None, ""


def fallback_finding(step: Any, infra: Any) -> str:
    """Numeric finding for `step`, falling back to row counts for pre-migration steps."""
    if getattr(step, "injection_flagged", False):
        return ""
    finding = getattr(step, "finding", "") or ""
    if finding:
        return str(finding)
    rows = getattr(step, "rows", None)
    if isinstance(rows, int):
        return _plural(rows, "result", "results")
    if infra is not None and getattr(infra, "outcome", None) == "ok":
        infra_rows = getattr(infra, "rows", None)
        if isinstance(infra_rows, int):
            return _plural(infra_rows, "result", "results")
    return ""


def _plural(n: int, singular: str, plural: str) -> str:
    return f"{n} {singular if n == 1 else plural}"


def _fmt_number(value: float) -> str:
    if not math.isfinite(value):
        return "0"
    if abs(value) >= 100 or value == int(value):
        return f"{value:.1f}".rstrip("0").rstrip(".")
    if abs(value) >= 1:
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{value:.4f}".rstrip("0").rstrip(".")
