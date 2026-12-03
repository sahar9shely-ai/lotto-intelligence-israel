"""Manager income breakdown: where every shekel of each plan's monthly yield goes.

Each active plan's monthly yield on its principal splits into four streams:

* investor cash      — paid to the investor every month        (monthly_rate_percent)
* investor savings   — accrues in the investor's fund          (savings_rate_percent)
* manager cash       — the manager's monthly fee               (manager_fee_percent)
* manager savings    — accrues in the manager's fund           (manager_savings_rate_percent)

For every stream the board shows: per month, received/accrued to date, still to come
until the plan ends, and the total at the end. Every figure is derived from the
existing calculations (calc_monthly, accrued_savings_for_plan, manager_savings_for_plan)
and from the payment rows themselves — nothing here writes or recalculates stored data.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from app.models.investments import Investor, InvestmentPlan
from app.services import investment_service as svc

STREAMS = ("investor_cash", "investor_savings", "manager_cash", "manager_savings")


def _zero() -> dict:
    return {key: 0.0 for key in STREAMS}


def _add(target: dict, source: dict) -> None:
    for key in STREAMS:
        target[key] = round(target[key] + source.get(key, 0.0), 2)


def is_personal_investor(investor: Investor) -> bool:
    """The manager's own portfolio: the investor linked to the personal login."""
    from app.services.auth_service import PERSONAL_INVESTOR_NAME, PERSONAL_USERNAME

    user = getattr(investor, "user", None)
    if user is not None and getattr(user, "username", None) == PERSONAL_USERNAME:
        return True
    return (investor.name or "").strip() == PERSONAL_INVESTOR_NAME


def plan_end_date(plan: InvestmentPlan) -> date:
    """Agreement end: start + duration (the date the closing agreement can be signed)."""
    return svc.add_months(plan.start_date, svc.plan_effective_duration(plan))


def plan_breakdown(plan: InvestmentPlan, today: Optional[date] = None) -> dict:
    today = today or svc.israel_today()
    end = plan_end_date(plan)
    _, cash_rate, savings_rate = svc.normalize_plan_rates(
        plan.plan_type or "monthly", plan.monthly_rate_percent, plan.savings_rate_percent or 0.0
    )
    manager_rate = plan.manager_fee_percent or 0.0
    manager_savings_rate = plan.manager_savings_rate_percent or 0.0
    monthly = {
        "investor_cash": svc.calc_monthly(plan.principal, cash_rate),
        "investor_savings": svc.calc_monthly(svc.plan_accrual_principal(plan), savings_rate),
        "manager_cash": svc.calc_monthly(plan.principal, manager_rate),
        "manager_savings": svc.calc_monthly(plan.principal, manager_savings_rate),
    }
    payments = list(plan.payments or [])
    paid = [p for p in payments if p.status == "paid"]
    open_rows = [p for p in payments if p.status in {"scheduled", "awaiting_confirmation"}]
    to_date = {
        "investor_cash": round(sum(p.investor_amount for p in paid), 2),
        "investor_savings": round(svc.accrued_savings_for_plan(plan, today), 2),
        "manager_cash": round(sum(p.manager_amount for p in paid), 2),
        "manager_savings": round(svc.manager_savings_for_plan(plan, today), 2),
    }
    at_end = {
        "investor_cash": round(to_date["investor_cash"] + sum(p.investor_amount for p in open_rows), 2),
        "investor_savings": round(svc.accrued_savings_for_plan(plan, end), 2),
        "manager_cash": round(to_date["manager_cash"] + sum(p.manager_amount for p in open_rows), 2),
        "manager_savings": round(svc.manager_savings_for_plan(plan, end), 2),
    }
    remaining = {key: round(max(0.0, at_end[key] - to_date[key]), 2) for key in STREAMS}
    duration = svc.plan_effective_duration(plan)
    return {
        "plan_id": plan.id,
        "plan_type": plan.plan_type or "monthly",
        "principal": plan.principal,
        "start_date": plan.start_date,
        "end_date": end,
        "duration_months": duration,
        "months_elapsed": svc.completed_months(plan.start_date, today, cap=duration),
        "rates": {
            "investor_cash": cash_rate,
            "investor_savings": savings_rate,
            "manager_cash": manager_rate,
            "manager_savings": manager_savings_rate,
        },
        "monthly": monthly,
        "monthly_total": round(sum(monthly.values()), 2),
        "to_date": to_date,
        "remaining": remaining,
        "at_end": at_end,
        "open_payments": len(open_rows),
        "overdue_payments": sum(1 for p in open_rows if p.due_date and p.due_date < today),
    }


def build_breakdown(investors: Iterable[Investor], today: Optional[date] = None) -> dict:
    today = today or svc.israel_today()
    rows: list[dict] = []
    totals = {"monthly": _zero(), "to_date": _zero(), "remaining": _zero(), "at_end": _zero()}
    closed_totals = {"manager_cash": 0.0, "manager_savings": 0.0}
    personal = {"monthly": _zero(), "to_date": _zero(), "remaining": _zero(), "at_end": _zero()}
    for inv in investors:
        if svc.is_admin_shell(inv):
            continue
        active = [p for p in (inv.plans or []) if p.status == "active" and not p.closed_on]
        closed = [p for p in (inv.plans or []) if p not in active]
        closed_manager_cash = round(sum(pay.manager_amount for p in closed for pay in (p.payments or [])
                                        if pay.status == "paid"), 2)
        closed_manager_savings = round(sum(svc.manager_savings_for_plan(p, today) for p in closed), 2)
        if not active and not closed_manager_cash and not closed_manager_savings:
            continue
        plans = [plan_breakdown(p, today) for p in sorted(active, key=lambda p: p.start_date)]
        row = {
            "investor_id": inv.id,
            "investor_name": inv.name,
            "is_personal": is_personal_investor(inv),
            "principal": round(sum(p.principal for p in active), 2),
            "plans": plans,
            "monthly": _zero(),
            "to_date": _zero(),
            "remaining": _zero(),
            "at_end": _zero(),
            "closed_plans": {
                "count": len([p for p in closed if p.closed_on or p.status == "completed"]),
                "manager_cash": closed_manager_cash,
                "manager_savings": closed_manager_savings,
            },
        }
        for plan in plans:
            for part in ("monthly", "to_date", "remaining", "at_end"):
                _add(row[part], plan[part])
        row["monthly_total"] = round(sum(row["monthly"].values()), 2)
        rows.append(row)
        for part in ("monthly", "to_date", "remaining", "at_end"):
            _add(totals[part], row[part])
            if row["is_personal"]:
                _add(personal[part], row[part])
        closed_totals["manager_cash"] = round(closed_totals["manager_cash"] + closed_manager_cash, 2)
        closed_totals["manager_savings"] = round(closed_totals["manager_savings"] + closed_manager_savings, 2)

    rows.sort(key=lambda r: (-(r["monthly"]["manager_cash"] + r["monthly"]["manager_savings"]), r["investor_name"]))

    def manager_view(part: dict) -> dict:
        return {"cash": part["manager_cash"], "savings": part["manager_savings"],
                "total": round(part["manager_cash"] + part["manager_savings"], 2)}

    manager = {
        "monthly": manager_view(totals["monthly"]),
        # Received to date includes plans that were already closed.
        "to_date": {
            "cash": round(totals["to_date"]["manager_cash"] + closed_totals["manager_cash"], 2),
            "savings": round(totals["to_date"]["manager_savings"] + closed_totals["manager_savings"], 2),
        },
        "remaining": manager_view(totals["remaining"]),
    }
    manager["to_date"]["total"] = round(manager["to_date"]["cash"] + manager["to_date"]["savings"], 2)
    manager["at_end"] = {
        "cash": round(manager["to_date"]["cash"] + manager["remaining"]["cash"], 2),
        "savings": round(manager["to_date"]["savings"] + manager["remaining"]["savings"], 2),
    }
    manager["at_end"]["total"] = round(manager["at_end"]["cash"] + manager["at_end"]["savings"], 2)

    def personal_view(part: dict) -> dict:
        return {"cash": part["investor_cash"], "savings": part["investor_savings"],
                "total": round(part["investor_cash"] + part["investor_savings"], 2)}

    return {
        "as_of": today,
        "streams": list(STREAMS),
        "investors": rows,
        "totals": {**totals, "monthly_total": round(sum(totals["monthly"].values()), 2)},
        "closed_plans": closed_totals,
        "manager": manager,
        # The manager's own portfolio as an investor (cash + savings on own principal).
        "personal": {
            "investor_id": next((r["investor_id"] for r in rows if r["is_personal"]), None),
            "monthly": personal_view(personal["monthly"]),
            "to_date": personal_view(personal["to_date"]),
            "remaining": personal_view(personal["remaining"]),
            "at_end": personal_view(personal["at_end"]),
        },
    }
