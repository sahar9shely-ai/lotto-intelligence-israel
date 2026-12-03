"""Investor board: the investor's own money in one view (read-only).

The investor's part of every plan's yield has two streams:

* cash     — paid to the investor every month            (monthly_rate_percent)
* savings  — accrues in the investor's savings and joins
             the principal at the end of the plan        (savings_rate_percent)

For each stream the board shows: per month, received / accrued to date, still to
come, and the total at the end — plus each plan's journey, the next payment and the
full payment schedule.

Every total is taken from the investor's home dashboard (get_dashboard), and every
per-plan figure from plan_metrics and the payment rows themselves, so the board shows
exactly the numbers the investor already sees elsewhere. Nothing here writes, and the
manager's share is never read into the result.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from app.models.investments import Investor, InvestmentPlan, Payment
from app.services import investment_service as svc

OPEN_STATUSES = ("scheduled", "awaiting_confirmation")


def _money(cash: float, savings: float) -> dict:
    cash = round(float(cash or 0), 2)
    savings = round(float(savings or 0), 2)
    return {"cash": cash, "savings": savings, "total": round(cash + savings, 2)}


def _has_savings_line(plan: InvestmentPlan) -> bool:
    """Same rule the investor summary uses for the savings balance."""
    kind, _, savings_rate = svc.normalize_plan_rates(
        plan.plan_type or "monthly", plan.monthly_rate_percent, plan.savings_rate_percent or 0.0
    )
    return kind != "monthly" and savings_rate > 0


def plan_end_date(plan: InvestmentPlan) -> date:
    """Agreement end: start + duration (the date the closing agreement can be signed)."""
    return svc.add_months(plan.start_date, svc.plan_effective_duration(plan))


def _payment_row(payment: Payment, *, amendment_pending: bool) -> dict:
    return {
        "id": payment.id,
        "plan_id": payment.plan_id,
        "month_number": payment.month_number,
        "due_date": payment.due_date,
        "amount": round(float(payment.investor_amount or 0), 2),
        "status": payment.status,
        "paid_at": payment.paid_at,
        "confirmed_on_behalf": bool(getattr(payment, "confirmed_on_behalf", False)),
        "date_amendment_pending": amendment_pending,
    }


def _plan_view(plan: InvestmentPlan, today: date) -> dict:
    metrics = svc.plan_metrics(plan, today)
    _, cash_rate, savings_rate = svc.normalize_plan_rates(
        plan.plan_type or "monthly", plan.monthly_rate_percent, plan.savings_rate_percent or 0.0
    )
    payments = list(plan.payments or [])
    paid_cash = sum(float(p.investor_amount or 0) for p in payments if p.status == "paid")
    open_rows = [p for p in payments if p.status in OPEN_STATUSES]
    open_cash = sum(float(p.investor_amount or 0) for p in open_rows)
    savings_now = float(metrics["current_savings_balance"] or 0) if _has_savings_line(plan) else 0.0
    savings_end = float(metrics["projected_savings_balance"] or 0)
    duration = svc.plan_effective_duration(plan)
    to_date = _money(paid_cash, savings_now)
    remaining = _money(open_cash, max(0.0, savings_end - savings_now))
    return {
        "plan_id": plan.id,
        "plan_type": plan.plan_type or "monthly",
        "principal": round(float(plan.principal or 0), 2),
        "start_date": plan.start_date,
        "end_date": plan_end_date(plan),
        "duration_months": duration,
        "months_elapsed": svc.completed_months(plan.start_date, today, cap=duration),
        "rates": {"cash": cash_rate, "savings": savings_rate},
        "monthly": _money(metrics["monthly_investor_payout"], metrics["monthly_savings_accrual"]),
        "to_date": to_date,
        "remaining": remaining,
        "at_end": _money(to_date["cash"] + remaining["cash"], to_date["savings"] + remaining["savings"]),
        # Savings already withdrawn / moved into the principal, and savings carried in
        # from an earlier plan — shown so the savings balance never looks unexplained.
        "savings_moved": round(float(metrics.get("savings_redeemed_total") or 0), 2),
        "savings_carried_in": round(float(metrics.get("rollover_savings_balance") or 0), 2),
        "open_payments": len(open_rows),
        "overdue_payments": sum(1 for p in open_rows if p.due_date and p.due_date < today),
    }


def build_investor_board(db: Session, investor_id: int, today: Optional[date] = None) -> Optional[dict]:
    today = today or svc.israel_today()
    investor = (
        db.query(Investor)
        .options(joinedload(Investor.plans).joinedload(InvestmentPlan.payments))
        .filter(Investor.id == investor_id)
        .first()
    )
    if investor is None:
        return None
    # Totals: the very figures of the investor's home dashboard (same plans, same rules).
    dash = svc.get_dashboard(db, investor_id=investor_id)

    plans = list(investor.plans or [])
    active = sorted((p for p in plans if p.status == "active"), key=lambda p: (p.start_date, p.id))
    earlier = [p for p in plans if p.status != "active"]
    plan_views = [_plan_view(p, today) for p in active]

    schedule: list[dict] = []
    for plan in active:
        amendment_pending = svc.pending_date_amendment(db, plan.id)
        for payment in plan.payments or []:
            schedule.append(_payment_row(payment, amendment_pending=amendment_pending))
    schedule.sort(key=lambda row: (row["due_date"], row["plan_id"], row["month_number"]))

    open_rows = [row for row in schedule if row["status"] in OPEN_STATUSES]
    awaiting = [row for row in open_rows if row["status"] == "awaiting_confirmation"]
    next_payment = (awaiting or open_rows or [None])[0]

    remaining_cash = sum(view["remaining"]["cash"] for view in plan_views)
    to_date = _money(dash["lifetime_investor_paid"], dash["current_savings_total"])
    at_end_savings = float(dash["projected_savings_total"] or 0)
    remaining = _money(remaining_cash, max(0.0, at_end_savings - to_date["savings"]))

    return {
        "as_of": today,
        "investor_id": investor.id,
        "investor_name": investor.name,
        "principal": dash["total_principal"],
        "available_balance": dash["available_balance"],
        "monthly": _money(dash["monthly_cash_payouts"], dash["monthly_savings_accruals"]),
        "to_date": to_date,
        "this_year": {"cash": dash["ytd_investor_paid"]},
        "remaining": remaining,
        "at_end": _money(to_date["cash"] + remaining["cash"], to_date["savings"] + remaining["savings"]),
        "end_date": max((view["end_date"] for view in plan_views), default=None),
        "plans": plan_views,
        "earlier_plans": {
            "count": sum(1 for p in earlier if p.closed_on or p.status == "completed"),
            "cash": round(sum(float(pay.investor_amount or 0) for p in earlier for pay in (p.payments or [])
                              if pay.status == "paid"), 2),
        },
        "next_payment": next_payment,
        "schedule": schedule,
    }
