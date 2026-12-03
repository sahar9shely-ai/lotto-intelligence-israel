"""Admin principal correction for an active plan whose opening amount was recorded wrong.

Money that sits in the investor's available balance moves into the plan, an amount
recorded there by mistake can be written off against the deposit it came from, and
the plan is recalculated from its start date:

* principal and accrual principal become the corrected amount (savings, fee and
  manager savings follow from the plan start date),
* unpaid months get the new monthly cash,
* months already paid at the old amount get one catch-up on the next unpaid month.

Nothing is deleted: every balance change is a new ledger row, the original principal
is kept on the plan, and an activity-log entry records who did it and why.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.investments import InvestmentPlan, Payment, PlanAgreement, WalletEntry
from app.services import investment_service as svc
from app.services import wallet_service as wallet


def _cents(value) -> int:
    return wallet.cents(value)


def build(db: Session, *, plan_id: int, new_principal, from_balance, write_off=0,
          write_off_entry_id: int | None = None, catch_up: bool = True) -> dict:
    """Validate and compute the full before/after picture. Never writes."""
    plan = db.get(InvestmentPlan, plan_id)
    if not plan:
        raise ValueError("המסלול לא נמצא")
    if plan.status != "active" or plan.closed_on:
        raise ValueError("אפשר לתקן קרן רק במסלול פעיל שלא נסגר")
    investor = plan.investor
    old_cents = _cents(round(plan.principal, 2))
    new_cents = _cents(new_principal)
    take_cents = _cents(from_balance)
    off_cents = _cents(write_off or 0)
    if new_cents <= old_cents:
        raise ValueError("תיקון קרן תומך רק בהגדלת הקרן")
    if new_cents - old_cents != take_cents:
        raise ValueError("ההפרש בקרן חייב להיות שווה לסכום שעובר מהיתרה הזמינה")
    balance = investor.available_balance_cents or 0
    if take_cents + off_cents > balance:
        raise ValueError("אין ביתרה הזמינה מספיק כסף לתיקון הזה")
    if off_cents and write_off_entry_id is None:
        raise ValueError("יש לציין את התוספת שממנה נמחק הסכום שנרשם בטעות")
    off_entry = None
    if write_off_entry_id is not None:
        off_entry = db.get(WalletEntry, write_off_entry_id)
        if (not off_entry or off_entry.investor_id != investor.id or off_entry.operation_type != "deposit"
                or off_cents <= 0 or off_cents > off_entry.amount_cents):
            raise ValueError("התוספת שנבחרה לתיקון אינה תקינה")
        if wallet.reversed_keys(db, [wallet.reversal_key(off_entry), f"deposit-correction:{off_entry.id}"]):
            raise ValueError("התוספת הזו כבר בוטלה או תוקנה")
    if db.query(PlanAgreement.id).filter(PlanAgreement.investor_id == investor.id,
                                         PlanAgreement.status == "pending").first():
        raise ValueError("יש בתיק הסכם הממתין לחתימה. השלימו או בטלו אותו לפני תיקון הקרן")
    payments = sorted(plan.payments or [], key=lambda p: p.month_number)
    if any(p.status == "awaiting_confirmation" for p in payments):
        raise ValueError("יש תשלום הממתין לאישור המשקיע. המתינו לאישור או בטלו את הבקשה לפני התיקון")

    new_principal_value = new_cents / 100
    _, cash_rate, savings_rate = svc.normalize_plan_rates(plan.plan_type or "monthly", plan.monthly_rate_percent,
                                                          plan.savings_rate_percent or 0)
    old_monthly = svc.calc_monthly(old_cents / 100, cash_rate)
    new_monthly = svc.calc_monthly(new_principal_value, cash_rate)
    new_fee = svc.calc_monthly(new_principal_value, plan.manager_fee_percent)
    paid = [p for p in payments if p.status == "paid"]
    scheduled = [p for p in payments if p.status == "scheduled"]
    catch_up_amount = round(sum(new_monthly - p.investor_amount for p in paid), 2) if catch_up else 0.0
    catch_up_month = scheduled[0].month_number if catch_up and catch_up_amount > 0 and scheduled else None
    if catch_up and catch_up_amount > 0 and catch_up_month is None:
        raise ValueError("אין תשלום עתידי שאפשר לצרף אליו את ההשלמה")
    after_balance = balance - take_cents - off_cents
    return {
        "plan_id": plan.id, "investor_id": investor.id, "investor_name": investor.name,
        "principal_before": old_cents / 100, "principal_after": new_principal_value,
        "from_balance": take_cents / 100, "write_off": off_cents / 100, "write_off_entry_id": write_off_entry_id,
        "balance_before": balance / 100, "balance_after": after_balance / 100,
        "monthly_cash_before": old_monthly, "monthly_cash_after": new_monthly,
        "monthly_savings_after": svc.calc_monthly(new_principal_value, savings_rate),
        "manager_fee_after": new_fee,
        "paid_months": [p.month_number for p in paid],
        "catch_up_amount": catch_up_amount, "catch_up_month": catch_up_month,
        "catch_up_due_date": next((p.due_date.isoformat() for p in scheduled if p.month_number == catch_up_month), None),
        "updated_payments": len(scheduled),
        "fingerprint": wallet.fingerprint({"plan": plan.id, "old": old_cents, "new": new_cents, "take": take_cents,
                                           "off": off_cents, "entry": write_off_entry_id, "catch": catch_up_amount,
                                           "balance": balance}),
    }


def apply(db: Session, *, plan_id: int, new_principal, from_balance, write_off=0, write_off_entry_id: int | None = None,
          catch_up: bool = True, reason: str, expected_fingerprint: str, actor_id: int) -> dict:
    reason = (reason or "").strip()
    if len(reason) < 2:
        raise ValueError("יש לכתוב סיבה לתיקון")
    wallet.begin_wallet_write(db)
    reference = db.get(InvestmentPlan, plan_id)
    if not reference:
        raise ValueError("המסלול לא נמצא")
    investor = wallet.lock_investor(db, reference.investor_id)
    db.refresh(reference)
    preview = build(db, plan_id=plan_id, new_principal=new_principal, from_balance=from_balance, write_off=write_off,
                    write_off_entry_id=write_off_entry_id, catch_up=catch_up)
    if preview["fingerprint"] != expected_fingerprint:
        raise ValueError("הנתונים השתנו מאז התצוגה המקדימה. הציגו שוב ואשרו")
    plan = reference
    digest = preview["fingerprint"]
    old_cents = _cents(preview["principal_before"])
    wallet.movement(db, investor, -_cents(preview["from_balance"]), "principal_correction",
                    f"principal-correction:{plan.id}:{old_cents}", digest, actor_id, plan.id, admin_notes=reason)
    if preview["write_off"]:
        wallet.movement(db, investor, -_cents(preview["write_off"]), "deposit_correction",
                        f"deposit-correction:{write_off_entry_id}", digest, actor_id, admin_notes=reason)
    if plan.principal_corrected_from is None:
        plan.principal_corrected_from = preview["principal_before"]
    plan.principal = preview["principal_after"]
    plan.accrual_principal = preview["principal_after"]
    plan.principal_corrected_at = datetime.now(timezone.utc).replace(tzinfo=None)
    plan.principal_correction_note = reason[:1000]
    plan.cash_catch_up_amount = preview["catch_up_amount"] or None
    plan.cash_catch_up_month = preview["catch_up_month"]
    for payment in plan.payments:
        if payment.status == "scheduled":
            payment.investor_amount = svc.planned_cash_for_month(plan, payment.month_number, preview["monthly_cash_after"])
            payment.manager_amount = preview["manager_fee_after"]
    from app.services.activity_service import log_activity
    log_activity(db, kind="plan_principal_corrected", title=f"תיקון קרן במסלול #{plan.id} · {investor.name}",
                 body=(f"קרן {preview['principal_before']:,.2f} ← {preview['principal_after']:,.2f} ₪ · "
                       f"מהיתרה {preview['from_balance']:,.2f} ₪"
                       + (f" · נמחק רישום שגוי {preview['write_off']:,.2f} ₪" if preview["write_off"] else "")
                       + (f" · השלמה {preview['catch_up_amount']:,.2f} ₪ בחודש {preview['catch_up_month']}" if preview["catch_up_amount"] else "")
                       + f" · {reason}"),
                 severity="warning", investor_id=investor.id, investor_name=investor.name,
                 entity_type="plan", entity_id=plan.id, href=f"/investors?investor_id={investor.id}&plan_id={plan.id}")
    db.flush()
    return preview
