"""
@file backend/app/api/run_stats.py
@description The spend dashboard of a workspace (GET /api/runs/stats,
roadmap M4): its runs over a period, the tool calls that failed, how
efficient the runs were, what the prompt cache saved and how full the
context windows got (ADR-087); and what ÆHub used of each provider and
model (roadmap point 7, the USAGE page).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List

from app.agent_engine.control import RunLimits, SpendLedger, current_period
from app.api.run_views import workspace_runs_since
from app.core.clock import utc_now
from app.core.security import Principal

logger = logging.getLogger(__name__)


_FAILED_TOOL_DECISIONS = {"DENY", "ERROR", "CANCELLED"}


def _workspace_runs(workspace_id: str, since: datetime) -> List[Dict[str, Any]]:
    """
    Run snapshots of a workspace created since a date.
    """
    return [
        {
            "run_id": row.id,
            "session_id": row.session_id,
            "status": str(row.status).lower(),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "usage": snapshot.get("usage") or {},
            # Which attempt the Critic accepted (1: the first answer).
            "attempts": int(snapshot.get("task_attempts") or 0),
        }
        for row, snapshot in workspace_runs_since(workspace_id, since)
    ]


def _failed_tool_calls(workspace_id: str, since: datetime) -> Dict[str, Any]:
    from app.core.db import SessionLocal
    from app.domain.models.audit import AuditLog

    by_tool: Dict[str, int] = defaultdict(int)

    with SessionLocal() as db:
        rows = (
            db.query(AuditLog.tool_name, AuditLog.decision)
            .filter(AuditLog.workspace_id == workspace_id, AuditLog.timestamp >= since)
            .all()
        )

    for tool_name, decision in rows:
        if decision in _FAILED_TOOL_DECISIONS:
            by_tool[tool_name] += 1

    return {"total": sum(by_tool.values()), "by_tool": dict(by_tool)}


# A run with this many model calls or more counts as a long task: the terse
# style's open question (ADR-087) is whether those need more Critic retries.
LONG_RUN_CALLS = 6


def efficiency_of(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    ADR-087 measured, not claimed: the prompt cache's hits and the money they
    saved net of the writes, how full the context windows got, and how often
    the Critic accepted the first answer on short and on long tasks.
    """
    from app.agent_engine.reply.style import terse_style_enabled
    from app.llm_config.context_window import compact_threshold
    from app.llm_config.pricing import CACHE_READ_SHARE, CACHE_WRITE_SHARE, price_for

    input_tokens = read = written = 0
    saved = 0.0
    fills: List[float] = []
    threshold = compact_threshold()
    first_try = {"short": [0, 0], "long": [0, 0]}

    for run in runs:
        usage = run["usage"]
        if run.get("status") == "completed" and int(run.get("attempts") or 0) > 0:
            length = "long" if len(usage.get("calls") or []) >= LONG_RUN_CALLS else "short"
            first_try[length][0] += 1
            first_try[length][1] += 1 if int(run["attempts"]) == 1 else 0
        for call in usage.get("calls") or []:
            call_read = int(call.get("cache_read_tokens") or 0)
            call_written = int(call.get("cache_write_tokens") or 0)
            input_tokens += int(call.get("input_tokens") or 0)
            read += call_read
            written += call_written
            if call_read or call_written:
                price = price_for(str(call.get("model") or "unknown"))[0] / 1_000_000
                saved += call_read * price * (1 - CACHE_READ_SHARE) - call_written * price * (CACHE_WRITE_SHARE - 1)
        if "peak_context_fill" in usage:
            fills.append(float(usage.get("peak_context_fill") or 0.0))

    return {
        "input_tokens": input_tokens,
        "cache_read_tokens": read,
        "cache_write_tokens": written,
        "cache_hit_ratio": round(read / input_tokens, 4) if input_tokens else 0.0,
        "cache_saved": round(saved, 6),
        "runs_measured": len(fills),
        "average_context_fill": round(sum(fills) / len(fills), 4) if fills else 0.0,
        "peak_context_fill": round(max(fills), 4) if fills else 0.0,
        "runs_compacted": sum(1 for fill in fills if fill >= threshold),
        "compact_at": threshold,
        "terse_style": terse_style_enabled(),
        "short_runs": first_try["short"][0],
        "short_first_try": round(first_try["short"][1] / first_try["short"][0], 4) if first_try["short"][0] else 0.0,
        "long_runs": first_try["long"][0],
        "long_first_try": round(first_try["long"][1] / first_try["long"][0], 4) if first_try["long"][0] else 0.0,
    }


def _providers_by_model() -> Dict[str, str]:
    """The provider the routing gives each model, read once."""
    from app.llm_config.routing import RoutingConfig, RoutingConfigError

    try:
        config = RoutingConfig.from_env()
    except RoutingConfigError:
        return {}
    return {target.model: target.provider for chain in config.chains.values() for target in chain}


def usage_by_model(runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    What ÆHub asked of each model over the runs (roadmap point 7): calls,
    tokens and cost, as the providers' answers reported them. Only what was
    measured: a model without a configured price has `priced` false, and its
    cost is the fallback estimate the budget used, never shown as a price.
    A plan's model (`chatgpt:`, `claude_code:`, `vibe:`, `gemini_plan:`)
    costs the plan, not tokens. Most expensive first.
    """
    from app.llm_config.pricing import PLAN_PREFIXES, price_for

    providers = _providers_by_model()
    rows: Dict[str, Dict[str, Any]] = {}
    for run in runs:
        for call in run["usage"].get("calls") or []:
            name = str(call.get("model") or "unknown")
            row = rows.setdefault(
                name, {"calls": 0, "input_tokens": 0, "total_tokens": 0, "cost": 0.0, "last_at": None}
            )
            row["calls"] += 1
            row["input_tokens"] += int(call.get("input_tokens") or 0)
            row["total_tokens"] += int(call.get("total_tokens") or 0)
            row["cost"] += float(call.get("cost") or 0.0)
            at = call.get("at")
            if isinstance(at, str) and (row["last_at"] is None or at > row["last_at"]):
                row["last_at"] = at

    found: List[Dict[str, Any]] = []
    for name, row in rows.items():
        plan = name.startswith(PLAN_PREFIXES)
        provider, _, model = name.partition(":") if plan else (providers.get(name) or None, "", name)
        found.append(
            {
                "provider": provider,
                "model": model,
                "plan": plan,
                **row,
                "cost": round(row["cost"], 6),
                "priced": plan or (name != "unknown" and not price_for(name)[2]),
            }
        )
    return sorted(found, key=lambda row: (-row["cost"], -row["calls"], row["model"]))


def build_stats(principal: Principal, days: int) -> Dict[str, Any]:
    since = utc_now() - timedelta(days=days)
    runs = _workspace_runs(principal.workspace_id, since)

    inferences: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    cost_by_session: Dict[str, float] = defaultdict(float)
    cost_by_role: Dict[str, float] = defaultdict(float)
    cost_by_model: Dict[str, float] = defaultdict(float)
    estimated = False

    for run in runs:
        usage = run["usage"]
        cost_by_session[run["session_id"]] += float(usage.get("cost") or 0.0)
        estimated = estimated or bool(usage.get("cost_estimated"))

        for call in usage.get("calls") or []:
            day = str(call.get("at", ""))[:10]
            model = str(call.get("model") or "unknown")
            inferences[day][model] += 1
            cost_by_role[str(call.get("role") or "unknown")] += float(call.get("cost") or 0.0)
            cost_by_model[model] += float(call.get("cost") or 0.0)

    limits = RunLimits.from_env()

    try:
        month_spent = SpendLedger.spent(principal.id, current_period())
    except Exception as exc:  # noqa: BLE001 - the stats show no month total when the ledger is unreadable
        logger.warning("Spend ledger unreadable for the stats: %s", exc)
        month_spent = None

    return {
        "days": days,
        "inferences_per_day": {day: dict(models) for day, models in sorted(inferences.items())},
        "cost_by_session": {session: round(cost, 6) for session, cost in cost_by_session.items()},
        "cost_by_role": {role: round(cost, 6) for role, cost in cost_by_role.items()},
        "cost_by_model": {model: round(cost, 6) for model, cost in cost_by_model.items()},
        "runs": [
            {
                "run_id": run["run_id"],
                "session_id": run["session_id"],
                "status": run["status"],
                "created_at": run["created_at"],
                "model_calls": int(run["usage"].get("model_calls") or 0),
                "tool_calls": int(run["usage"].get("tool_calls") or 0),
                "total_tokens": int(run["usage"].get("total_tokens") or 0),
                "cost": round(float(run["usage"].get("cost") or 0.0), 6),
            }
            for run in runs[:50]
        ],
        "failed_tool_calls": _failed_tool_calls(principal.workspace_id, since),
        "cost_estimated": estimated,
        "budget": {
            "period": current_period(),
            "month_spent": month_spent,
            "monthly_budget": limits.monthly_budget,
            "max_run_cost": limits.max_run_cost,
        },
        "efficiency": efficiency_of(runs),
        "usage_by_model": usage_by_model(runs),
        # When ÆHub read its own records (the USAGE page's last reading).
        "read_at": utc_now().isoformat(),
    }


__all__ = ["LONG_RUN_CALLS", "build_stats", "efficiency_of", "usage_by_model"]
