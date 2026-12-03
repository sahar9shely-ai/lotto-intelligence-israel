from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.db.investment_base import InvestmentBase
from app.db.investment_session import get_investment_db, investment_engine
from app.models import auth as auth_models  # noqa: F401
from app.models import investments as investment_models  # noqa: F401
from app.models import push as push_models  # noqa: F401
from app.models.auth import User
from app.models.investments import Investor, InvestmentPlan, InvestmentTopupRequest, Payment, Quote
from app.schemas.investments import (
    DashboardOut,
    DocumentVaultOut,
    InvestorCreate,
    InvestorOut,
    InvestorUpdate,
    PaymentNudgeListOut,
    PaymentOut,
    PaymentReportOut,
    PaymentUpdate,
    PlanCreate,
    PlanOut,
    PlanSettleRequest,
    PlanSettleResult,
    PlanUpdate,
    QuoteConvert,
    QuoteCreate,
    QuoteOut,
    QuoteUpdate,
    SavingsActionRequest,
    SavingsActionResult,
    SettingsOut,
    SettingsUpdate,
    SiteStatusOut,
    SlackAnnounceOut,
    TopupRequestApprove,
    TopupRequestCreate,
    TopupRequestDecision,
    TopupRequestOut,
    TopupRequestSign,
)
from app.security.auth import get_current_user, is_manager, is_system_admin, require_manager, require_system_admin
from app.services import auth_service as auth_svc
from app.services import investment_service as svc
from app.services import wallet_service as wallet_svc
from sqlalchemy.exc import IntegrityError, OperationalError
from pydantic import BaseModel, Field, StrictBool, StrictInt, field_validator


class WalletWithdrawalRequest(BaseModel):
    amount: float = Field(gt=0)
    operation_key: str = Field(min_length=8, max_length=80)
    # Optional: the date the investor actually asked. Recorded together with the
    # withdrawal in one transaction, so a refused withdrawal leaves nothing behind.
    requested_on: date | None = None


class WalletReversalRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class WalletDepositRequest(BaseModel):
    amount: float = Field(gt=0, le=20_000_000, allow_inf_nan=False)
    operation_key: str = Field(min_length=8, max_length=80)


class WalletTransferRequest(BaseModel):
    recipient_investor_id: StrictInt = Field(gt=0)
    amount: Decimal = Field(gt=0, le=20_000_000, decimal_places=2, allow_inf_nan=False)
    operation_key: str = Field(min_length=8, max_length=80)
    request_confirmed: StrictBool
    expected_source_balance: Decimal = Field(ge=0, le=20_000_000, decimal_places=2, allow_inf_nan=False)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("request_confirmed")
    @classmethod
    def confirmation_required(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("יש לאשר שהעברת הכספים התבקשה")
        return value

    @field_validator("operation_key")
    @classmethod
    def nonblank_operation_key(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("מזהה הפעולה לא תקין")
        return value

router = APIRouter(prefix="/api/v1/investments", tags=["investments"])

InvestmentBase.metadata.create_all(bind=investment_engine)


def init_investment_db() -> None:
    import logging
    import os

    from app.db.investment_session import IS_SQLITE, InvestmentSessionLocal
    from app.db.schema_migrate import ensure_schema

    ensure_schema(investment_engine)
    if IS_SQLITE and (os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID")):
        logging.getLogger(__name__).warning(
            "SQLite on Render is ephemeral — passwords and usernames vanish on every deploy. "
            "Set DATABASE_URL to a Neon Postgres connection string."
        )

    db = InvestmentSessionLocal()
    try:
        svc.seed_defaults(db)
        from app.core.config import settings as app_settings
        from app.services.payment_schedule_reconciliation import run_configured_payment_timing_repairs
        run_configured_payment_timing_repairs(investment_engine, app_settings.payment_timing_repair_plan_ids)
        svc.repair_reporting_year_plans(db)
        try:
            auth_svc.purge_used_plaintext_passwords(db)
        except Exception:
            db.rollback()
            logging.getLogger(__name__).exception("plaintext password cleanup failed on startup")
        svc.sync_track_continuity(db)
        try:
            svc.record_overdue_payment_nudge_events(db)
        except Exception:
            logging.getLogger(__name__).exception(
                "payment confirmation nudge scan failed on startup"
            )
    finally:
        db.close()


def _scope_investor_id(user: User, requested: Optional[int] = None) -> Optional[int]:
    if is_manager(user):
        return requested
    if requested is not None and requested != user.investor_id:
        raise HTTPException(status_code=403, detail="אין גישה לנתונים של משקיע אחר")
    return user.investor_id


@router.post("/seed")
def seed(
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    return svc.seed_defaults(db)


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(
    investor_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    # Investors always see themselves. Managers may filter to one investor or all.
    if is_manager(user):
        scoped = investor_id
    else:
        scoped = user.investor_id
    data = svc.get_dashboard(db, investor_id=scoped)
    return data if is_manager(user) else svc.redact_private_manager_data(data)


@router.get("/investor-board")
def investor_board(
    investor_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    """The investor's own board. An investor always gets their own (another id → 403);
    the admin may open any investor's board to see exactly what that investor sees."""
    from app.services import investor_board_service as board_svc

    scoped = _scope_investor_id(user, investor_id)
    if scoped is None:
        raise HTTPException(status_code=400, detail="בחרו משקיע כדי לפתוח את הלוח שלו")
    board = board_svc.build_investor_board(db, scoped)
    if board is None:
        raise HTTPException(status_code=404, detail="המשקיע לא נמצא")
    return board if is_manager(user) else svc.redact_private_manager_data(board)


@router.get("/documents", response_model=DocumentVaultOut)
def list_documents(
    investor_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    """Per-investor document vault: signed contracts, offers, monthly/yearly reports."""
    scoped = _scope_investor_id(user, investor_id)
    if scoped is None:
        raise HTTPException(status_code=400, detail="בחרו משקיע כדי לפתוח את כספת המסמכים")
    investor = db.query(Investor).filter(Investor.id == scoped).first()
    if not investor:
        raise HTTPException(status_code=404, detail="המשקיע לא נמצא")
    return svc.list_document_vault(db, investor=investor)


@router.get("/settings", response_model=SettingsOut)
def get_settings(
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    return _serialize_settings(svc.ensure_settings(db))


@router.get("/site-status", response_model=SiteStatusOut)
def get_site_status(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    """Readable by every logged-in user — drives the global update banner."""
    from app.db.investment_session import storage_status

    settings = svc.ensure_settings(db)
    public_url = None
    # Managers see the live tunnel URL so bookmarks stay current after free-tunnel rotates.
    if is_manager(user):
        public_url = _read_public_url()
    store = storage_status()
    return {
        "site_updating": bool(getattr(settings, "site_updating", False)),
        "site_updating_message": getattr(settings, "site_updating_message", None)
        or "האתר בעדכון כרגע — ייתכנו שינויים זמניים בתצוגה.",
        "public_url": public_url,
        "data_store": store["data_store"],
        "data_persistent": store["data_persistent"],
    }


@router.patch("/settings", response_model=SettingsOut)
def update_settings(
    payload: SettingsUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    settings = svc.ensure_settings(db)
    data = payload.model_dump(exclude_unset=True)
    # Empty string clears the assistant key; omit field to leave unchanged.
    if "assistant_api_key" in data and data["assistant_api_key"] is not None:
        raw = str(data["assistant_api_key"]).strip()
        data["assistant_api_key"] = raw or None
    if "assistant_provider" in data and data["assistant_provider"]:
        prov = str(data["assistant_provider"]).strip().lower()
        if prov not in {"gemini", "openai"}:
            raise HTTPException(status_code=400, detail="ספק לא נתמך")
        data["assistant_provider"] = prov
    changed = sorted(data.keys())
    for key, value in data.items():
        setattr(settings, key, value)
    if "manager_display_name" in data:
        manager = db.query(Investor).filter(Investor.is_manager.is_(True)).first()
        if manager:
            manager.name = data["manager_display_name"]
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="settings_updated",
        title="הגדרות המערכת עודכנו",
        body="שדות: " + (", ".join(changed) if changed else "ללא שינוי"),
        severity="info",
        actor=user,
        entity_type="settings",
        href="/settings",
    )
    db.commit()
    db.refresh(settings)
    return _serialize_settings(settings)


def _serialize_settings(settings) -> dict:
    from app.services.assistant_service import _llm_credentials

    provider, key = _llm_credentials(settings)
    return {
        "default_monthly_rate_percent": settings.default_monthly_rate_percent,
        "default_manager_fee_percent": settings.default_manager_fee_percent,
        "default_duration_months": settings.default_duration_months,
        "currency_symbol": settings.currency_symbol,
        "manager_display_name": settings.manager_display_name,
        "site_updating": bool(getattr(settings, "site_updating", False)),
        "site_updating_message": getattr(settings, "site_updating_message", None)
        or "האתר בעדכון כרגע — ייתכנו שינויים זמניים בתצוגה.",
        "slack_webhook_url": getattr(settings, "slack_webhook_url", None) or None,
        "assistant_provider": provider or "gemini",
        "assistant_api_key_set": bool(key),
        "assistant_api_key_hint": (f"…{key[-4:]}" if len(key) >= 4 else None) if key else None,
    }


def _read_public_url() -> str | None:
    from pathlib import Path

    for candidate in (
        Path("/workspace/.public-url"),
        Path(__file__).resolve().parents[4] / ".public-url",
        Path.cwd() / ".public-url",
    ):
        try:
            if candidate.is_file():
                value = candidate.read_text(encoding="utf-8").strip() or None
                if value:
                    return value
        except OSError:
            continue
    return None


def _post_slack_open_link(webhook: str, public_url: str) -> tuple[bool, str]:
    import json
    import urllib.error
    import urllib.request

    text = (
        "*תזרים — כניסה מהירה*\n"
        f"<{public_url}|לחצו כאן לפתיחת המערכת>\n"
        f"`{public_url}`"
    )
    payload = {
        "text": text,
        "blocks": [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": "*תזרים — כניסה מהירה לעבודה*",
                },
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "פתח את תזרים", "emoji": True},
                        "url": public_url,
                        "style": "primary",
                    }
                ],
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"קישור חי: `{public_url}`",
                    }
                ],
            },
        ],
    }
    req = urllib.request.Request(
        webhook,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if resp.status < 300:
                return True, "נשלח ל-Slack"
            return False, body or f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return False, detail or str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


@router.post("/announce-public-url", response_model=SlackAnnounceOut)
def announce_public_url(
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Post the live public URL to Slack for one-click open from work chat."""
    settings = svc.ensure_settings(db)
    webhook = (getattr(settings, "slack_webhook_url", None) or "").strip()
    public_url = _read_public_url()
    if not public_url:
        raise HTTPException(status_code=400, detail="אין קישור ציבורי פעיל כרגע")
    if not webhook:
        raise HTTPException(
            status_code=400,
            detail="חסר Slack Webhook — הגדירו בהגדרות כדי לשתף לצ'אט העבודה",
        )
    ok, detail = _post_slack_open_link(webhook, public_url)
    if not ok:
        raise HTTPException(status_code=502, detail=f"שליחה ל-Slack נכשלה: {detail}")
    return {"sent": True, "detail": detail, "public_url": public_url}


@router.get("/investors", response_model=list[InvestorOut])
def list_investors(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    query = db.query(Investor).options(
        joinedload(Investor.plans).joinedload(InvestmentPlan.payments),
        joinedload(Investor.user),
    )
    if not is_manager(user):
        query = query.filter(Investor.id == user.investor_id)
    investors = query.order_by(Investor.name).all()
    for investor in investors:
        svc.sync_investor_track_continuity(db, investor)
    book = [i for i in investors if not svc.is_admin_shell(i)]
    rows = [svc.serialize_investor(i, db=db) for i in book]
    db.commit()
    return rows if is_manager(user) else svc.redact_private_manager_data(rows)


@router.post("/investors", response_model=InvestorOut, status_code=201)
def create_investor(
    payload: InvestorCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    if payload.is_manager:
        raise HTTPException(status_code=403, detail="הרשאות מנהל שמורות לחשבון האדמין בלבד")
    data = payload.model_dump(exclude={"email", "username", "password"})
    investor = Investor(**data)
    db.add(investor)
    db.flush()

    try:
        auth_svc.ensure_user_for_investor(
            db,
            investor,
            username=payload.username,
            email=payload.email.strip() if payload.email else None,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="investor_created",
        title=f"משקיע חדש · {investor.name}",
        body=(f"משתמש: {payload.username}" if payload.username else "ללא משתמש גישה"),
        severity="success",
        actor=user,
        investor_id=investor.id,
        investor_name=investor.name,
        entity_type="investor",
        entity_id=investor.id,
        href="/investors",
    )
    db.commit()
    investor = (
        db.query(Investor)
        .options(joinedload(Investor.plans), joinedload(Investor.user))
        .filter(Investor.id == investor.id)
        .one()
    )
    return svc.serialize_investor(investor, db=db)


@router.patch("/investors/{investor_id}", response_model=InvestorOut)
def update_investor(
    investor_id: int,
    payload: InvestorUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    if not is_manager(user) and investor_id != user.investor_id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    # Investors may only update phone/notes on themselves
    if not is_manager(user):
        allowed = payload.model_dump(exclude_unset=True)
        if any(k not in {"phone", "notes"} for k in allowed):
            raise HTTPException(status_code=403, detail="ניתן לעדכן רק טלפון והערות")

    investor = (
        db.query(Investor)
        .options(joinedload(Investor.plans), joinedload(Investor.user))
        .filter(Investor.id == investor_id)
        .first()
    )
    if not investor:
        raise HTTPException(status_code=404, detail="Investor not found")
    if payload.is_manager:
        raise HTTPException(status_code=403, detail="הרשאות מנהל שמורות לחשבון האדמין בלבד")
    changed = sorted(payload.model_dump(exclude_unset=True).keys())
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(investor, key, value)
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="investor_updated",
        title=f"פרטי משקיע עודכנו · {investor.name}",
        body="שדות: " + (", ".join(changed) if changed else "ללא שינוי"),
        severity="info",
        actor=user,
        investor_id=investor.id,
        investor_name=investor.name,
        entity_type="investor",
        entity_id=investor.id,
        href="/investors",
    )
    db.commit()
    db.refresh(investor)
    row = svc.serialize_investor(investor, db=db)
    return row if is_manager(user) else svc.redact_private_manager_data(row)


@router.get("/plans", response_model=list[PlanOut])
def list_plans(
    investor_id: Optional[int] = None,
    status: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    scoped = _scope_investor_id(user, investor_id)
    query = db.query(InvestmentPlan).options(
        joinedload(InvestmentPlan.investor),
        joinedload(InvestmentPlan.payments),
        joinedload(InvestmentPlan.source_request),
    )
    if scoped is not None:
        query = query.filter(InvestmentPlan.investor_id == scoped)
    if status:
        query = query.filter(InvestmentPlan.status == status)
    if scoped is not None:
        svc.sync_track_continuity(db, investor_id=scoped)
    else:
        svc.sync_track_continuity(db)
    db.commit()
    plans = query.order_by(InvestmentPlan.start_date.desc()).all()
    hide_fees = not is_manager(user)
    return [
        svc.serialize_plan(p, hide_fees=hide_fees)
        for p in plans
        if not svc.is_admin_shell(p.investor)
    ]


@router.post("/plans", response_model=PlanOut, status_code=201)
def create_plan(
    payload: PlanCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    raise HTTPException(status_code=409, detail="פתיחת מסלול מחייבת הסכם חדש וחתימת המשקיע. יש להכין הסכם דרך טופס מסלול חדש")


@router.patch("/plans/{plan_id}", response_model=PlanOut)
def update_plan(
    plan_id: int,
    payload: PlanUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    plan = (
        db.query(InvestmentPlan)
        .options(joinedload(InvestmentPlan.investor), joinedload(InvestmentPlan.payments))
        .filter(InvestmentPlan.id == plan_id)
        .first()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    try:
        svc.require_plan_dates_settled(db, plan)
    except svc.PendingDateAmendmentError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if plan.closed_on:
        raise HTTPException(status_code=409, detail="מסלול סגור נשמר כהיסטוריה ואינו ניתן לעריכה")
    from app.models.investments import PlanAgreement
    signed = db.query(PlanAgreement).filter(PlanAgreement.plan_id == plan.id, PlanAgreement.status == "signed").first()
    if signed and any(getattr(payload, field) is not None and getattr(payload, field) != getattr(plan, field)
                      for field in ("principal", "start_date", "duration_months", "monthly_rate_percent", "savings_rate_percent", "plan_type", "status")):
        raise HTTPException(status_code=409, detail="תנאי מסלול חתום אינם ניתנים לשינוי ללא הסכם חדש")
    if signed and "first_payment_date" in payload.model_fields_set and payload.first_payment_date != plan.first_payment_date:
        raise HTTPException(status_code=409, detail="מועד תשלום של מסלול חתום אינו ניתן לשינוי ללא הסכם חדש")
    if payload.status == "completed":
        raise HTTPException(status_code=409, detail="יש לסגור מסלול באמצעות פעולת סגירת מסלול")
    if payload.manager_savings_rate_percent is not None and payload.manager_savings_rate_percent != plan.manager_savings_rate_percent:
        if plan.manager_savings_rate_percent > 0:
            raise HTTPException(status_code=409, detail="כדי לשנות חיסכון מנהל קיים יש לסגור ולפתוח מסלול חדש, לשמירת ההיסטוריה")
        plan.manager_savings_start_date = max(plan.start_date, svc.israel_today())
    if plan.manager_savings_rate_percent > 0 and (
        (payload.principal is not None and payload.principal != plan.principal)
        or (payload.start_date is not None and payload.start_date != plan.start_date)
    ):
        raise HTTPException(status_code=409, detail="כדי לשנות קרן או תאריך במסלול עם חיסכון מנהל יש לסגור ולפתוח מסלול חדש")

    old_start = plan.start_date
    old_first_payment = plan.first_payment_date
    old_duration = plan.duration_months
    data = payload.model_dump(exclude_unset=True, exclude={"regenerate_schedule"})
    if payload.first_payment_date is not None and payload.first_payment_date < svc.add_months(payload.start_date or plan.start_date, 1):
        raise HTTPException(status_code=409, detail="התשלום הראשון יכול לחול רק חודש לפחות לאחר תחילת המסלול")
    for key, value in data.items():
        setattr(plan, key, value)
    kind, monthly_rate, savings_rate = svc.normalize_plan_rates(
        getattr(plan, "plan_type", None) or "monthly",
        plan.monthly_rate_percent,
        getattr(plan, "savings_rate_percent", 0.0) or 0.0,
    )
    plan.plan_type = kind
    plan.monthly_rate_percent = monthly_rate
    plan.savings_rate_percent = savings_rate
    # Manager principal edit rebases accrual base (full terms change).
    if "principal" in data:
        plan.accrual_principal = float(plan.principal or 0)
    inv_name = plan.investor.name if plan.investor else ""
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="plan_updated",
        title=f"מסלול עודכן · {inv_name}",
        body="שדות: " + (", ".join(sorted(data.keys())) if data else "ללא שינוי"),
        severity="info",
        actor=user,
        investor_id=plan.investor_id,
        investor_name=inv_name or None,
        entity_type="plan",
        entity_id=plan.id,
        href="/investors",
    )
    db.commit()

    start_changed = plan.start_date != old_start or plan.first_payment_date != old_first_payment
    duration_changed = plan.duration_months != old_duration
    money_changed = any(
        field in data
        for field in (
            "principal",
            "plan_type",
            "monthly_rate_percent",
            "savings_rate_percent",
            "manager_fee_percent",
        )
    )
    should_regen = (
        payload.regenerate_schedule or money_changed or start_changed or duration_changed
    )
    if should_regen:
        # Only move due dates when start/duration were explicitly changed.
        svc.generate_payment_schedule(
            db,
            plan,
            realign_dates=start_changed or duration_changed,
        )

    plan = (
        db.query(InvestmentPlan)
        .options(joinedload(InvestmentPlan.investor), joinedload(InvestmentPlan.payments))
        .filter(InvestmentPlan.id == plan_id)
        .one()
    )
    return svc.serialize_plan(plan)


@router.post("/plans/{plan_id}/close", response_model=PlanOut)
def close_plan_to_wallet(plan_id: int, user: User = Depends(require_manager), db: Session = Depends(get_investment_db)):
    raise HTTPException(status_code=409, detail="סגירת מסלול מחייבת הסכם סיום וחתימת המשקיע")


def _log_wallet_activity(db: Session, *, kind: str, title: str, body: str, user: User, investor: Investor | None,
                         entity_id: int | None, severity: str = "info") -> None:
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind=kind,
        title=title,
        body=body,
        severity=severity,
        actor=user,
        investor_id=investor.id if investor else None,
        investor_name=investor.name if investor else None,
        entity_type="wallet",
        entity_id=entity_id,
        href=f"/investors?investor_id={investor.id}&section=balance" if investor else "/investors",
    )


@router.post("/investors/{investor_id}/wallet/deposit")
def deposit_available_balance(investor_id: int, payload: WalletDepositRequest, user: User = Depends(require_system_admin), db: Session = Depends(get_investment_db)):
    investor = db.get(Investor, investor_id)
    if not investor:
        raise HTTPException(status_code=404, detail="המשקיע לא נמצא")
    try:
        before = wallet_svc.replay(db, payload.operation_key, investor_id, wallet_svc.fingerprint(
            {"investor_id": investor_id, "amount_cents": wallet_svc.cents(payload.amount), "kind": "deposit"}))
        entry = wallet_svc.deposit(db, investor_id, payload.amount, payload.operation_key, user.id)
        if before is None:
            _log_wallet_activity(db, kind="wallet_deposit", title=f"תוספת כסף ליתרה · {investor.name}",
                                 body=f"{entry.amount_cents / 100:,.2f} ₪ · יתרה אחרי: {entry.balance_after_cents / 100:,.2f} ₪",
                                 user=user, investor=investor, entity_id=entry.id, severity="success")
        db.commit()
        return {"id": entry.id, "amount": entry.amount_cents / 100, "balance_after": entry.balance_after_cents / 100}
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc) if isinstance(exc, ValueError) else "הפעולה כבר בוצעה. רעננו את הנתונים") from exc


def _withdrawal_eligible_on(db: Session, investor_id: int):
    """Earliest date an active (not cancelled) withdrawal notice allows a withdrawal."""
    from app.models.investments import PlanNotice
    notices = db.query(PlanNotice).filter(PlanNotice.investor_id == investor_id, PlanNotice.purpose == "withdraw",
                                          PlanNotice.cancelled_at.is_(None)).all()
    dates = [svc.add_months(n.requested_on, 1) for n in notices]
    return min(dates) if dates else None


@router.post("/investors/{investor_id}/wallet/withdraw")
def withdraw_available_balance(investor_id: int, payload: WalletWithdrawalRequest, user: User = Depends(require_manager), db: Session = Depends(get_investment_db)):
    from app.models.investments import PlanNotice
    investor = db.get(Investor, investor_id)
    if not investor:
        raise HTTPException(status_code=404, detail="המשקיע לא נמצא")
    today = svc.israel_today()
    eligible = _withdrawal_eligible_on(db, investor_id)
    new_notice = None
    if payload.requested_on is not None and not (eligible and eligible <= today):
        if payload.requested_on > today:
            raise HTTPException(status_code=409, detail="מועד הבקשה אינו יכול להיות בעתיד")
        requested_eligible = svc.add_months(payload.requested_on, 1)
        if requested_eligible > today:
            raise HTTPException(status_code=409, detail=(
                f"נדרש חודש מראש: לפי מועד הבקשה ניתן יהיה למשוך החל מ־{requested_eligible.strftime('%d/%m/%Y')}. "
                "לא נרשם דבר. אפשר לרשום את הבקשה בלבד ולחזור למשיכה במועד."))
        new_notice = PlanNotice(investor_id=investor_id, purpose="withdraw", requested_on=payload.requested_on,
                                actor_user_id=user.id, notes="נרשם יחד עם רישום המשיכה")
        eligible = requested_eligible
    if not (eligible and eligible <= today):
        raise HTTPException(status_code=409, detail="משיכת כספים מחייבת בקשה מתועדת חודש מראש")
    try:
        wallet_svc.begin_wallet_write(db)
        before = wallet_svc.replay(db, payload.operation_key, investor_id, wallet_svc.fingerprint(
            {"investor_id": investor_id, "amount_cents": wallet_svc.cents(payload.amount), "kind": "withdraw"}))
        if new_notice is not None and before is None:
            db.add(new_notice)
            db.flush()
        entry = wallet_svc.withdraw(db, investor_id, payload.amount, payload.operation_key, user.id)
        if before is None:
            _log_wallet_activity(db, kind="wallet_withdraw", title=f"משיכה מהיתרה · {investor.name}",
                                 body=f"{-entry.amount_cents / 100:,.2f} ₪ · יתרה אחרי: {entry.balance_after_cents / 100:,.2f} ₪",
                                 user=user, investor=investor, entity_id=entry.id, severity="warning")
        db.commit()
        return {"id": entry.id, "amount": -entry.amount_cents / 100, "balance_after": entry.balance_after_cents / 100}
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc) if isinstance(exc, ValueError) else "הפעולה כבר בוצעה. רעננו את הנתונים") from exc


@router.post("/investors/{investor_id}/wallet/entries/{entry_id}/reverse")
def reverse_wallet_entry(investor_id: int, entry_id: int, payload: WalletReversalRequest,
                         user: User = Depends(require_system_admin), db: Session = Depends(get_investment_db)):
    """Admin correction: add an opposite movement. History is kept, never edited."""
    from app.models.investments import WalletEntry
    entry = db.get(WalletEntry, entry_id)
    if not entry or entry.investor_id != investor_id:
        raise HTTPException(status_code=404, detail="התנועה לא נמצאה בתיק זה")
    original_type = entry.operation_type
    try:
        rows = wallet_svc.reverse_entry(db, entry_id, user.id, payload.reason)
        labels = {"deposit": "תוספת כסף", "withdraw": "משיכה", "transfer_out": "העברה", "transfer_in": "העברה"}
        amount = abs(entry.amount_cents) / 100
        for row in rows:
            investor = db.get(Investor, row.investor_id) if row.investor_id else None
            _log_wallet_activity(db, kind="wallet_reversal",
                                 title=f"ביטול {labels.get(original_type, 'תנועה')} · {investor.name if investor else ''}",
                                 body=f"{amount:,.2f} ₪ · סיבה: {payload.reason.strip()} · יתרה אחרי: {row.balance_after_cents / 100:,.2f} ₪",
                                 user=user, investor=investor, entity_id=row.id, severity="warning")
        db.commit()
        return {"reversed_entry_id": entry_id, "entries": [
            {"id": row.id, "investor_id": row.investor_id, "type": row.operation_type,
             "amount": row.amount_cents / 100, "balance_after": row.balance_after_cents / 100} for row in rows]}
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc) if isinstance(exc, ValueError) else "הפעולה כבר בוטלה. רעננו את הנתונים") from exc


@router.post("/investors/{source_id}/wallet/transfer")
def transfer_available_balance(source_id: int, payload: WalletTransferRequest,
                               user: User = Depends(require_system_admin), db: Session = Depends(get_investment_db)):
    try:
        from app.models.investments import WalletTransfer
        is_replay = db.query(WalletTransfer.id).filter(WalletTransfer.operation_key == payload.operation_key).first() is not None
        receipt = wallet_svc.transfer(db, source_id, payload.recipient_investor_id, payload.amount,
                                      payload.operation_key, user.id, request_confirmed=payload.request_confirmed,
                                      expected_source_balance=payload.expected_source_balance, notes=payload.notes)
        if not is_replay:
            source_inv = db.get(Investor, receipt.source_investor_id)
            recipient_inv = db.get(Investor, receipt.recipient_investor_id)
            _log_wallet_activity(db, kind="wallet_transfer",
                                 title=f"העברה בין יתרות · {source_inv.name if source_inv else ''} ← {recipient_inv.name if recipient_inv else ''}",
                                 body=f"{receipt.amount_cents / 100:,.2f} ₪" + (f" · {payload.notes.strip()}" if payload.notes and payload.notes.strip() else ""),
                                 user=user, investor=source_inv, entity_id=None, severity="warning")
        db.commit()
        return {"transfer_id": receipt.id, "source_investor_id": receipt.source_investor_id,
                "recipient_investor_id": receipt.recipient_investor_id, "amount": receipt.amount_cents / 100,
                "source_balance_after": receipt.source_balance_after_cents / 100,
                "recipient_balance_after": receipt.recipient_balance_after_cents / 100}
    except wallet_svc.InvestorNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc) if isinstance(exc, ValueError) else "מזהה הפעולה כבר שימש. רעננו ונסו שוב") from exc
    except OperationalError as exc:
        db.rollback()
        # SQLite write contention / PostgreSQL retryable transaction conflicts.
        code = getattr(exc.orig, "sqlite_errorcode", None)
        sqlstate = getattr(exc.orig, "sqlstate", None)
        if code in {5, 6, 517} or sqlstate in {"40001", "40P01", "55P03"}:
            raise HTTPException(status_code=409, detail="היתרה מתעדכנת בפעולה אחרת. רעננו ונסו שוב") from exc
        raise


@router.get("/investors/{investor_id}/wallet")
def investor_wallet_history(investor_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_investment_db)):
    if not is_manager(user) and investor_id != user.investor_id:
        raise HTTPException(status_code=403, detail="אין גישה למשקיע זה")
    from app.models.investments import WalletEntry
    investor = db.get(Investor, investor_id)
    if not investor:
        raise HTTPException(status_code=404, detail="המשקיע לא נמצא")
    entries = db.query(WalletEntry).filter(WalletEntry.investor_id == investor_id).order_by(WalletEntry.id.desc()).all()
    admin = is_system_admin(user)
    done = wallet_svc.reversed_keys(db, [wallet_svc.reversal_key(row) for row in entries]) if admin else set()

    def correction(row) -> dict:
        if not admin:
            return {}
        reversed_already = wallet_svc.reversal_key(row) in done
        block = wallet_svc.reversal_block_reason(db, row, already_reversed=reversed_already) \
            if row.operation_type in wallet_svc.REVERSIBLE_TYPES else None
        return {"notes": row.admin_notes, "reversed": reversed_already,
                "reversible": row.operation_type in wallet_svc.REVERSIBLE_TYPES and block is None,
                "reversal_blocked_reason": block if row.operation_type in wallet_svc.REVERSIBLE_TYPES else None}

    return {"available_balance": (investor.available_balance_cents or 0) / 100, "entries": [
        {"id": row.id, "plan_id": row.plan_id, "type": row.operation_type,
         "amount": row.amount_cents / 100, "balance_after": row.balance_after_cents / 100,
         "created_at": row.created_at, "transfer_id": row.transfer_id,
         "counterparty_investor_id": row.counterparty_investor_id, "counterparty_name": row.counterparty_name,
         **correction(row)} for row in entries
    ], **({"withdrawal_eligible_on": _withdrawal_eligible_on(db, investor_id)} if is_manager(user) else {})}


@router.delete("/plans/{plan_id}", status_code=204)
def delete_plan(
    plan_id: int,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    plan = (
        db.query(InvestmentPlan)
        .options(joinedload(InvestmentPlan.investor))
        .filter(InvestmentPlan.id == plan_id)
        .first()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    if plan.closed_on:
        raise HTTPException(status_code=409, detail="מסלול שנסגר לחשבון היתרה הזמינה נשמר כהיסטוריה ואינו ניתן למחיקה")
    from app.models.investments import PlanAgreement
    if db.query(PlanAgreement).filter(PlanAgreement.plan_id == plan.id).first():
        raise HTTPException(status_code=409, detail="מסלול המקושר להסכם נשמר בהיסטוריה ואינו ניתן למחיקה")
    from app.models.investments import WalletEntry
    db.query(WalletEntry).filter(WalletEntry.plan_id == plan_id).update({"plan_id": None}, synchronize_session=False)
    inv_name = plan.investor.name if plan.investor else ""
    inv_id = plan.investor_id
    principal = float(plan.principal or 0)
    # Clear successor links pointing at this plan so SQLite FK allows delete.
    db.query(InvestmentPlan).filter(
        InvestmentPlan.successor_plan_id == plan_id
    ).update({"successor_plan_id": None}, synchronize_session=False)
    db.query(InvestmentTopupRequest).filter(
        InvestmentTopupRequest.created_plan_id == plan_id
    ).update({"created_plan_id": None}, synchronize_session=False)
    db.delete(plan)
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="plan_deleted",
        title=f"מסלול נמחק · {inv_name}",
        body=f"קרן הייתה {principal:,.0f} ₪",
        severity="warning",
        actor=user,
        investor_id=inv_id,
        investor_name=inv_name or None,
        entity_type="plan",
        entity_id=plan_id,
        href="/investors",
    )
    db.commit()
    return None


def _require_owned_topup(user: User, request: InvestmentTopupRequest) -> None:
    if is_manager(user):
        return
    if request.investor_id != user.investor_id:
        raise HTTPException(status_code=403, detail="אין הרשאה לבקשה הזו")


def _serialize_topup(request, user: User, *, include_signatures: bool = False) -> dict:
    return svc.serialize_topup_request(
        request,
        hide_fees=not is_manager(user),
        include_signatures=include_signatures,
    )


@router.get("/investment-requests", response_model=list[TopupRequestOut])
def list_investment_requests(
    status: Optional[str] = None,
    investor_id: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    scoped = _scope_investor_id(user, investor_id)
    return svc.list_topup_requests(
        db,
        investor_id=scoped,
        status=status,
        hide_fees=not is_manager(user),
    )


@router.get("/investment-requests/{request_id}", response_model=TopupRequestOut)
def get_investment_request(
    request_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    request = svc._load_topup_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="הבקשה לא נמצאה")
    _require_owned_topup(user, request)
    return _serialize_topup(request, user, include_signatures=True)


@router.post("/investment-requests", response_model=TopupRequestOut, status_code=201)
def create_investment_request(
    payload: TopupRequestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    if is_manager(user):
        target_id = payload.investor_id or user.investor_id
        if not target_id:
            raise HTTPException(status_code=400, detail="בחרו משקיע לבקשה")
    else:
        target_id = user.investor_id
        if payload.investor_id and payload.investor_id != user.investor_id:
            raise HTTPException(status_code=403, detail="אפשר לפתוח בקשה רק עבור עצמך")
    if not target_id:
        raise HTTPException(status_code=400, detail="אין משקיע משויך לחשבון")
    investor = db.query(Investor).filter(Investor.id == target_id).first()
    if not investor:
        raise HTTPException(status_code=404, detail="Investor not found")
    try:
        request = svc.create_topup_request(
            db,
            investor=investor,
            amount=payload.amount,
            notes=payload.notes,
            actor_user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="topup_created",
        title=f"בקשת מסלול חדשה · {investor.name}",
        body=f"סכום מבוקש: {payload.amount:,.0f} ₪",
        severity="warning",
        actor=user,
        investor_id=investor.id,
        investor_name=investor.name,
        entity_type="topup",
        entity_id=request.id,
        href="/investors",
        commit=True,
    )
    return _serialize_topup(request, user)


@router.post("/investment-requests/{request_id}/cancel", response_model=TopupRequestOut)
def cancel_investment_request(
    request_id: int,
    payload: TopupRequestDecision = TopupRequestDecision(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    request = svc._load_topup_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="הבקשה לא נמצאה")
    _require_owned_topup(user, request)
    try:
        updated = svc.cancel_topup_request(
            db,
            request=request,
            actor_user_id=user.id,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    inv_name = updated.investor.name if updated.investor else ""
    activity_svc.log_activity(
        db,
        kind="topup_cancelled",
        title=f"בקשת מסלול בוטלה · {inv_name}",
        body=payload.notes or "הבקשה בוטלה",
        severity="info",
        actor=user,
        investor_id=updated.investor_id,
        investor_name=inv_name or None,
        entity_type="topup",
        entity_id=updated.id,
        href="/investors",
        commit=True,
    )
    return _serialize_topup(updated, user)


@router.post("/investment-requests/{request_id}/reject", response_model=TopupRequestOut)
def reject_investment_request(
    request_id: int,
    payload: TopupRequestDecision = TopupRequestDecision(),
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    request = svc._load_topup_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="הבקשה לא נמצאה")
    try:
        updated = svc.reject_topup_request(
            db,
            request=request,
            actor_user_id=user.id,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    inv_name = updated.investor.name if updated.investor else ""
    activity_svc.log_activity(
        db,
        kind="topup_rejected",
        title=f"בקשת מסלול נדחתה · {inv_name}",
        body=payload.notes or "הבקשה נדחתה על ידי מנהל",
        severity="warning",
        actor=user,
        investor_id=updated.investor_id,
        investor_name=inv_name or None,
        entity_type="topup",
        entity_id=updated.id,
        href="/investors",
        commit=True,
    )
    return _serialize_topup(updated, user)


@router.post("/investment-requests/{request_id}/approve", response_model=TopupRequestOut)
def approve_investment_request(
    request_id: int,
    payload: TopupRequestApprove,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    request = svc._load_topup_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="הבקשה לא נמצאה")
    try:
        updated = svc.approve_topup_request(
            db,
            request=request,
            plan_type=payload.plan_type,
            monthly_rate_percent=payload.monthly_rate_percent,
            savings_rate_percent=payload.savings_rate_percent,
            manager_fee_percent=payload.manager_fee_percent,
            start_date=payload.start_date,
            duration_months=payload.duration_months,
            actor_user_id=user.id,
            principal=payload.principal,
            notes=payload.notes,
            generate_schedule=payload.generate_schedule,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    inv_name = updated.investor.name if updated.investor else ""
    activity_svc.log_activity(
        db,
        kind="topup_approved",
        title=f"בקשת מסלול אושרה · {inv_name}",
        body="נפתח מסלול חדש לפי הבקשה",
        severity="success",
        actor=user,
        investor_id=updated.investor_id,
        investor_name=inv_name or None,
        entity_type="topup",
        entity_id=updated.id,
        href="/investors",
        commit=True,
    )
    return _serialize_topup(updated, user)


@router.post("/investment-requests/{request_id}/sign", response_model=TopupRequestOut)
def sign_investment_request(
    request_id: int,
    payload: TopupRequestSign,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    request = svc._load_topup_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="הבקשה לא נמצאה")
    if is_manager(user):
        party = "manager"
    else:
        _require_owned_topup(user, request)
        party = "investor"
    try:
        updated = svc.sign_topup_contract(
            db,
            request=request,
            party=party,
            typed_name=payload.typed_name,
            signature_png=payload.signature_png,
            accepted_terms=payload.accepted_terms,
            actor_user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    inv_name = updated.investor.name if updated.investor else ""
    party_label = "מנהל" if party == "manager" else "משקיע"
    activity_svc.log_activity(
        db,
        kind="topup_signed",
        title=f"חתימה על בקשת מסלול · {inv_name}",
        body=f"נחתם על ידי {party_label}",
        severity="warning",
        actor=user,
        investor_id=updated.investor_id,
        investor_name=inv_name or None,
        entity_type="topup",
        entity_id=updated.id,
        href="/investors",
        commit=True,
    )
    return _serialize_topup(updated, user, include_signatures=True)


@router.post("/investment-requests/{request_id}/reverse", response_model=TopupRequestOut)
def reverse_investment_request(
    request_id: int,
    payload: TopupRequestDecision = TopupRequestDecision(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    request = svc._load_topup_request(db, request_id)
    if not request:
        raise HTTPException(status_code=404, detail="הבקשה לא נמצאה")
    _require_owned_topup(user, request)
    try:
        updated = svc.reverse_topup_investment(
            db,
            request=request,
            actor_user_id=user.id,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    inv_name = updated.investor.name if updated.investor else ""
    activity_svc.log_activity(
        db,
        kind="topup_reversed",
        title=f"ביטול מסלול מבקשה · {inv_name}",
        body=payload.notes or "המסלול בוטל והבקשה הוחזרה",
        severity="urgent",
        actor=user,
        investor_id=updated.investor_id,
        investor_name=inv_name or None,
        entity_type="topup",
        entity_id=updated.id,
        href="/investors",
        commit=True,
    )
    return _serialize_topup(updated, user)


def _load_plan_for_savings(db: Session, plan_id: int) -> InvestmentPlan:
    plan = (
        db.query(InvestmentPlan)
        .options(
            joinedload(InvestmentPlan.investor),
            joinedload(InvestmentPlan.payments),
            joinedload(InvestmentPlan.savings_actions),
        )
        .filter(InvestmentPlan.id == plan_id)
        .first()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    return plan


def _assert_plan_access(user: User, plan: InvestmentPlan) -> None:
    if is_manager(user):
        return
    if plan.investor_id != user.investor_id:
        raise HTTPException(status_code=403, detail="Forbidden")


@router.post(
    "/plans/{plan_id}/savings/withdraw",
    response_model=SavingsActionResult,
)
def withdraw_savings(
    plan_id: int,
    payload: SavingsActionRequest,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Pull available savings out of the pot (does not change קרן). Manager only."""
    raise HTTPException(status_code=409, detail="משיכת כספים תתבצע מהיתרה הזמינה לאחר הסכם סיום חתום, ולא מתוך מסלול פעיל")


@router.post(
    "/plans/{plan_id}/savings/transfer-to-principal",
    response_model=SavingsActionResult,
)
def transfer_savings_to_principal(
    plan_id: int,
    payload: SavingsActionRequest,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Move available savings into קרן. Manager only."""
    raise HTTPException(status_code=409, detail="הוספת חיסכון לקרן מחייבת סיום מסלול והסכם חדש חתום")


@router.post(
    "/plans/{plan_id}/savings/settle",
    response_model=PlanSettleResult,
)
def settle_savings_action(
    plan_id: int,
    payload: PlanSettleRequest,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Legacy settlement is superseded by atomic closure to the available account."""
    raise HTTPException(status_code=409, detail="יש לסגור את המסלול לחשבון היתרה הזמינה, ואז למשוך או לפתוח מסלול חדש")

@router.post("/remove-from-calendar-year")
def remove_from_calendar_year(
    year: int = Query(...),
    investor_id: int = Query(...),
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Remove an investor from a reporting year so they no longer appear in that year's report."""
    from app.models.investments import PlanAgreement
    if db.query(PlanAgreement).filter(PlanAgreement.investor_id == investor_id).first():
        raise HTTPException(status_code=409, detail="תיק עם הסכמים נשמר בהיסטוריה ואינו ניתן להסרה מהדוחות")
    return svc.remove_investor_from_calendar_year(db, year=year, investor_id=investor_id)


@router.post("/plans/{plan_id}/regenerate-schedule", response_model=list[PaymentOut])
def regenerate_schedule(
    plan_id: int,
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
    realign_dates: bool = Query(default=False),
):
    plan = db.query(InvestmentPlan).filter(InvestmentPlan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    try:
        svc.generate_payment_schedule(db, plan, realign_dates=realign_dates)
    except svc.PendingDateAmendmentError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    payments = (
        db.query(Payment)
        .options(joinedload(Payment.investor))
        .filter(Payment.plan_id == plan_id)
        .order_by(Payment.month_number)
        .all()
    )
    return [svc.serialize_payment(p) for p in payments]


@router.get("/plans/{plan_id}/status-report")
def plan_status_report(
    plan_id: int,
    year: Optional[int] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    """Month-by-month portfolio status from plan start: cash + savings + cumulative."""
    plan = (
        db.query(InvestmentPlan)
        .options(joinedload(InvestmentPlan.investor), joinedload(InvestmentPlan.payments))
        .filter(InvestmentPlan.id == plan_id)
        .first()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    if not is_manager(user) and plan.investor_id != user.investor_id:
        raise HTTPException(status_code=403, detail="Forbidden")
    report = svc.build_plan_status_report(plan, year=year)
    if not is_manager(user):
        for month in report.get("months") or []:
            month.pop("manager_amount", None)
    return report


@router.post("/sync-payment-amounts")
def sync_all_payment_amounts(
    year: Optional[int] = Query(default=None),
    investor_id: Optional[int] = Query(default=None),
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Sync cash amounts on payments to current plan rates without moving dates."""
    query = db.query(InvestmentPlan).options(
        joinedload(InvestmentPlan.payments),
        joinedload(InvestmentPlan.investor),
    )
    if investor_id is not None:
        query = query.filter(InvestmentPlan.investor_id == investor_id)
    plans = query.all()
    plans = [plan for plan in plans if year is None or any(p.due_date and p.due_date.year == year for p in plan.payments)
             or (plan.start_date and plan.start_date.year == year)]
    wallet_svc.begin_wallet_write(db)
    for target_investor_id in sorted({plan.investor_id for plan in plans}):
        wallet_svc.lock_investor(db, target_investor_id)
    try:
        for plan in plans:
            svc.require_plan_dates_settled(db, plan)
    except svc.PendingDateAmendmentError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    synced = []
    for plan in plans:
        if year is not None:
            has_year = any(
                p.due_date and p.due_date.year == year for p in (plan.payments or [])
            ) or (plan.start_date and plan.start_date.year == year)
            if not has_year:
                continue
        result = svc.sync_payment_amounts(db, plan, commit=False)
        # Also fill any missing months without moving dates.
        svc.generate_payment_schedule(db, plan, realign_dates=False, commit=False)
        synced.append(
            {
                "plan_id": plan.id,
                "investor_id": plan.investor_id,
                "investor_name": plan.investor.name if plan.investor else "",
                **result,
            }
        )
    db.commit()
    # Historical reporting repairs run after the atomic payment sync. Signed
    # agreements are excluded by their existing preservation guard.
    restored = svc.repair_midyear_reporting_plans(db)
    return {
        "year": year,
        "synced": synced,
        "count": len(synced),
        "reporting_plans_clipped": restored.get("clipped", 0),
        "reporting_plans_restored": restored.get("restored", 0),
    }


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(
    investor_id: Optional[int] = None,
    plan_id: Optional[int] = None,
    status: Optional[str] = None,
    year: Optional[int] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    scoped = _scope_investor_id(user, investor_id)
    query = db.query(Payment).options(joinedload(Payment.investor))
    if scoped is not None:
        query = query.filter(Payment.investor_id == scoped)
    if plan_id is not None:
        query = query.filter(Payment.plan_id == plan_id)
    if status:
        query = query.filter(Payment.status == status)
    if year is not None:
        query = query.filter(
            Payment.due_date >= date(year, 1, 1),
            Payment.due_date <= date(year, 12, 31),
        )
        payments = query.order_by(Payment.due_date.asc(), Payment.id.asc()).all()
    else:
        payments = query.order_by(Payment.due_date.desc(), Payment.id.desc()).all()

    # Preserve separate plans' payment history even when their dates coincide.
    priority = {
        "paid": 3,
        "awaiting_confirmation": 2,
        "scheduled": 1,
        "skipped": 0,
    }
    unique: dict[tuple[int, date], Payment] = {}
    for payment in payments:
        key = (payment.plan_id, payment.month_number)
        prior = unique.get(key)
        if prior is None or priority.get(payment.status, 0) > priority.get(prior.status, 0):
            unique[key] = payment
    ordered = sorted(
        unique.values(),
        key=lambda p: (p.due_date, p.id),
        reverse=year is None,
    )
    return [
        svc.serialize_payment(p) if is_manager(user) else svc.redact_private_manager_data(svc.serialize_payment(p))
        for p in ordered
        if not svc.is_admin_shell(p.investor)
    ]


@router.get("/manager-income")
def manager_income(
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Manager-only: fee from each investor + own (Sahar) investment return per month."""
    return svc.get_manager_income_board(db)


@router.get("/payment-report", response_model=PaymentReportOut)
def payment_report(
    year: int = Query(...),
    investor_id: Optional[int] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    scoped = _scope_investor_id(user, investor_id)
    data = svc.get_payment_report(db, year=year, investor_id=scoped)
    return data if is_manager(user) else svc.redact_private_manager_data(data)


@router.post("/open-calendar-year")
def open_calendar_year(
    year: int = Query(...),
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Reporting must not create unsigned financial plans."""
    raise HTTPException(status_code=409, detail="לוח השנה מציג מסלולים קיימים. פתיחת מסלול חדש מחייבת הסכם וחתימה")


@router.post("/payments/mark-year-paid")
def mark_year_paid(
    year: int = Query(...),
    investor_id: Optional[int] = None,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Send confirmation requests for all scheduled payments in a calendar year."""
    try:
        return svc.mark_year_payments_paid(db, year=year, investor_id=investor_id, actor=user)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/align-calendar-year")
def align_calendar_year(
    year: Optional[int] = Query(default=None),
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Keep agreed dates and paid history unchanged."""
    raise HTTPException(status_code=409, detail="תאריכי המסלולים נשמרים לפי ההסכמים; אין יישור אוטומטי לתחילת שנה")


@router.get("/payments/confirmation-nudges", response_model=PaymentNudgeListOut)
def list_confirmation_nudges(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    """Awaiting-confirmation payments that waited 3 Israel business days (Sun–Thu)."""
    scoped = None if is_manager(user) else user.investor_id
    items = svc.list_payment_confirmation_nudges(db, investor_id=scoped)
    try:
        svc.record_overdue_payment_nudge_events(db)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("payment nudge activity scan failed")
    from app.services.israel_business_days import NUDGE_AFTER_BUSINESS_DAYS

    return {
        "items": items,
        "after_business_days": NUDGE_AFTER_BUSINESS_DAYS,
        "calendar": "israel_sun_thu",
    }


@router.patch("/payments/{payment_id}", response_model=PaymentOut)
def update_payment(
    payment_id: int,
    payload: PaymentUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    payment = (
        db.query(Payment)
        .options(joinedload(Payment.investor))
        .filter(Payment.id == payment_id)
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")

    try:
        svc.require_payment_dates_settled(db, payment)
    except svc.PendingDateAmendmentError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    data = payload.model_dump(exclude_unset=True)

    # Manager "mark paid" becomes a confirmation request to the investor.
    if data.get("status") == "paid":
        svc.request_payment_confirmation(db, payment=payment, actor=user)
        db.refresh(payment)
        from app.services import activity_service as activity_svc

        activity_svc.log_activity(
            db,
            kind="payment_awaiting",
            title=f"תשלום נשלח לאישור · {payment.investor.name if payment.investor else ''}",
            body=f"סכום למשקיע ממתין לאישור קבלה",
            severity="warning",
            actor=user,
            investor_id=payment.investor_id,
            investor_name=payment.investor.name if payment.investor else None,
            entity_type="payment",
            entity_id=payment.id,
            href="/payments",
            commit=True,
        )
        return svc.serialize_payment(payment)

    previous_status = payment.status
    next_status = data.get("status")
    if next_status is not None and next_status != previous_status:
        plan = db.get(InvestmentPlan, payment.plan_id)
        if plan is not None and plan.closed_on:
            raise HTTPException(status_code=409, detail="המסלול נסגר בהסכם חתום; סטטוס התשלומים שלו נשמר כהיסטוריה")
        if "paid" in {previous_status, next_status}:
            from app.models.investments import PlanAgreement
            pending_close = db.query(PlanAgreement.id).filter(
                PlanAgreement.plan_id == payment.plan_id, PlanAgreement.kind == "close",
                PlanAgreement.status == "pending").first()
            if pending_close:
                raise HTTPException(status_code=409, detail=(
                    "קיים הסכם סיום הממתין לחתימה שמבוסס על התשלומים הנוכחיים. "
                    "בטלו אותו לפני שינוי סטטוס התשלום, ואז הכינו הסכם מעודכן"))
    if data.get("status") in {"scheduled", "skipped"}:
        data["paid_at"] = None
        payment.confirmation_requested_at = None
        svc.clear_payment_confirmation(payment)
    for key, value in data.items():
        setattr(payment, key, value)
    if next_status is not None and next_status != previous_status:
        from app.services import activity_service as activity_svc

        labels = {"scheduled": "מתוכנן", "skipped": "דולג / בוטל", "awaiting_confirmation": "ממתין לאישור", "paid": "בוצע"}
        title = {
            ("awaiting_confirmation", "scheduled"): "בקשת אישור תשלום בוטלה",
            ("paid", "scheduled"): "תשלום שאושר הוחזר למתוכנן",
        }.get((previous_status, next_status), "סטטוס תשלום עודכן")
        investor_name = payment.investor.name if payment.investor else ""
        activity_svc.log_activity(
            db,
            kind="payment_status_reverted" if next_status in {"scheduled", "skipped"} else "payment_status_changed",
            title=f"{title} · {investor_name}",
            body=(f"{payment.due_date.strftime('%m/%Y')} · {payment.investor_amount:,.2f} ₪ · "
                  f"{labels.get(previous_status, previous_status)} ← {labels.get(next_status, next_status)}"),
            severity="warning" if previous_status == "paid" else "info",
            actor=user,
            investor_id=payment.investor_id,
            investor_name=investor_name or None,
            entity_type="payment",
            entity_id=payment.id,
            href="/payments",
        )
    db.commit()
    db.refresh(payment)
    return svc.serialize_payment(payment)


@router.post("/payments/{payment_id}/confirm", response_model=PaymentOut)
def confirm_payment(
    payment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    payment = (
        db.query(Payment)
        .options(joinedload(Payment.investor))
        .filter(Payment.id == payment_id)
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    try:
        svc.confirm_payment(db, payment=payment, actor=user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409 if isinstance(exc, svc.PendingDateAmendmentError) else 400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="payment_confirmed",
        title=f"תשלום אושר · {payment.investor.name if payment.investor else ''}",
        body="המשקיע אישר קבלת תשלום",
        severity="success",
        actor=user,
        investor_id=payment.investor_id,
        investor_name=payment.investor.name if payment.investor else None,
        entity_type="payment",
        entity_id=payment.id,
        href="/payments",
        commit=True,
    )
    db.refresh(payment)
    return svc.serialize_payment(payment) if is_manager(user) else svc.redact_private_manager_data(svc.serialize_payment(payment))


class ConfirmOnBehalfRequest(BaseModel):
    note: str = Field(min_length=2, max_length=500)


@router.post("/payments/{payment_id}/confirm-on-behalf", response_model=PaymentOut)
def confirm_payment_on_behalf(
    payment_id: int,
    payload: ConfirmOnBehalfRequest,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    """Admin confirms receipt for an investor who cannot do it in the app (e.g. by phone)."""
    payment = (
        db.query(Payment)
        .options(joinedload(Payment.investor))
        .filter(Payment.id == payment_id)
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="התשלום לא נמצא")
    plan = db.get(InvestmentPlan, payment.plan_id)
    if plan is not None and plan.closed_on:
        raise HTTPException(status_code=409, detail="המסלול נסגר בהסכם חתום; סטטוס התשלומים שלו נשמר כהיסטוריה")
    from app.models.investments import PlanAgreement
    if db.query(PlanAgreement.id).filter(PlanAgreement.plan_id == payment.plan_id, PlanAgreement.kind == "close",
                                         PlanAgreement.status == "pending").first():
        raise HTTPException(status_code=409, detail=(
            "קיים הסכם סיום הממתין לחתימה שמבוסס על התשלומים הנוכחיים. "
            "בטלו אותו לפני אישור התשלום, ואז הכינו הסכם מעודכן"))
    try:
        svc.confirm_payment_on_behalf(db, payment=payment, actor=user, note=payload.note)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    investor_name = payment.investor.name if payment.investor else ""
    activity_svc.log_activity(
        db,
        kind="payment_confirmed_on_behalf",
        title=f"תשלום אושר בשם המשקיע · {investor_name}",
        body=(f"{payment.due_date.strftime('%m/%Y')} · {payment.investor_amount:,.2f} ₪ · "
              f"אושר על ידי המנהל · {payload.note.strip()}"),
        severity="success",
        actor=user,
        investor_id=payment.investor_id,
        investor_name=investor_name or None,
        entity_type="payment",
        entity_id=payment.id,
        href="/payments",
        commit=True,
    )
    db.refresh(payment)
    return svc.serialize_payment(payment)


@router.post("/payments/{payment_id}/reject", response_model=PaymentOut)
def reject_payment(
    payment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    payment = (
        db.query(Payment)
        .options(joinedload(Payment.investor))
        .filter(Payment.id == payment_id)
        .first()
    )
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    try:
        svc.reject_payment_confirmation(db, payment=payment, actor=user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=409 if isinstance(exc, svc.PendingDateAmendmentError) else 400, detail=str(exc)) from exc
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="payment_rejected",
        title=f"אישור תשלום נדחה · {payment.investor.name if payment.investor else ''}",
        body="המשקיע דחה קבלת תשלום — יש לבדוק",
        severity="urgent",
        actor=user,
        investor_id=payment.investor_id,
        investor_name=payment.investor.name if payment.investor else None,
        entity_type="payment",
        entity_id=payment.id,
        href="/payments",
        commit=True,
    )
    db.refresh(payment)
    return svc.serialize_payment(payment) if is_manager(user) else svc.redact_private_manager_data(svc.serialize_payment(payment))


@router.get("/quotes", response_model=list[QuoteOut])
def list_quotes(
    _: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    quotes = db.query(Quote).order_by(Quote.created_at.desc()).all()
    return [svc.serialize_quote(q) for q in quotes]


@router.get("/quotes/{quote_id}", response_model=QuoteOut)
def get_quote(
    quote_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_investment_db),
):
    quote = db.query(Quote).filter(Quote.id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail="ההצעה לא נמצאה")
    if is_manager(user):
        return svc.serialize_quote(quote)
    investor = db.query(Investor).filter(Investor.id == user.investor_id).first()
    if not investor or not svc.quote_belongs_to_investor(
        quote,
        investor,
        username=user.username,
        investor_phone=getattr(investor, "phone", None),
    ):
        raise HTTPException(status_code=403, detail="אין גישה להצעה הזו")
    return svc.serialize_quote(quote, hide_fees=True, hide_secrets=True)


def _quote_access_username(value: Optional[str]) -> Optional[str]:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return auth_svc.validate_username(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/quotes", response_model=QuoteOut, status_code=201)
def create_quote(
    payload: QuoteCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    data = payload.model_dump()
    kind, monthly_rate, savings_rate = svc.normalize_plan_rates(
        data.get("plan_type") or "monthly",
        data.get("monthly_rate_percent") or 0,
        data.get("savings_rate_percent") or 0,
    )
    data["plan_type"] = kind
    data["monthly_rate_percent"] = monthly_rate
    data["savings_rate_percent"] = savings_rate
    data["phone"] = (data.get("phone") or "").strip() or None
    data["access_username"] = _quote_access_username(data.get("access_username"))
    data["access_password"] = (data.get("access_password") or "").strip() or None
    data["status"] = "pending"
    quote = Quote(**data)
    db.add(quote)
    db.commit()
    db.refresh(quote)
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="quote_created",
        title=f"הצעה חדשה · {quote.prospect_name}",
        body=f"קרן {quote.principal:,.0f} ₪ · {quote.duration_months} חודשים",
        severity="info",
        actor=user,
        investor_name=quote.prospect_name,
        entity_type="quote",
        entity_id=quote.id,
        href="/quotes",
        commit=True,
    )
    return svc.serialize_quote(quote)


@router.patch("/quotes/{quote_id}", response_model=QuoteOut)
def update_quote(
    quote_id: int,
    payload: QuoteUpdate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    quote = db.query(Quote).filter(Quote.id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    if not svc.quote_is_editable(quote.status):
        payload_data = payload.model_dump(exclude_unset=True)
        if payload_data.keys() - {"status"}:
            raise HTTPException(status_code=400, detail="לא ניתן לערוך הצעה סגורה או שהושלמה")
    for key, value in payload.model_dump(exclude_unset=True).items():
        if key == "status":
            try:
                svc.validate_quote_status_transition(quote.status, str(value))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            value = svc.normalize_quote_status(str(value))
        if key == "access_username":
            value = _quote_access_username(value if isinstance(value, str) else None)
        elif key in {"phone", "access_password"}:
            value = (value or "").strip() or None
        setattr(quote, key, value)
    kind, monthly_rate, savings_rate = svc.normalize_plan_rates(
        getattr(quote, "plan_type", None) or "monthly",
        quote.monthly_rate_percent,
        getattr(quote, "savings_rate_percent", 0.0) or 0.0,
    )
    quote.plan_type = kind
    quote.monthly_rate_percent = monthly_rate
    quote.savings_rate_percent = savings_rate
    status_changed = "status" in payload.model_dump(exclude_unset=True)
    if svc.normalize_quote_status(quote.status) == "rejected":
        quote.access_password = None  # a rejected prospect never needs a login
    db.commit()
    db.refresh(quote)
    if status_changed:
        from app.services import activity_service as activity_svc

        st = svc.normalize_quote_status(quote.status)
        activity_svc.log_activity(
            db,
            kind=f"quote_{st}",
            title=f"הצעה · {quote.prospect_name} · {st}",
            body=f"סטטוס הצעה עודכן ל־{st}",
            severity="success" if st == "approved" else "warning" if st == "rejected" else "info",
            actor=user,
            investor_name=quote.prospect_name,
            entity_type="quote",
            entity_id=quote.id,
            href="/quotes",
            commit=True,
        )
    return svc.serialize_quote(quote)


@router.delete("/quotes/{quote_id}", status_code=204)
def delete_quote(
    quote_id: int,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    quote = db.query(Quote).filter(Quote.id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail="Quote not found")
    if quote.status == "converted":
        raise HTTPException(
            status_code=400,
            detail="לא ניתן למחוק הצעה שהושלמה ונפתח מסלול",
        )
    name = quote.prospect_name
    db.delete(quote)
    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="quote_deleted",
        title=f"הצעה נמחקה · {name}",
        body="ההצעה הוסרה מהמערכת",
        severity="warning",
        actor=user,
        investor_name=name,
        entity_type="quote",
        entity_id=quote_id,
        href="/quotes",
    )
    db.commit()
    return None


@router.post("/quotes/{quote_id}/convert")
def convert_quote(
    quote_id: int,
    payload: QuoteConvert,
    user: User = Depends(require_manager),
    db: Session = Depends(get_investment_db),
):
    quote = db.query(Quote).filter(Quote.id == quote_id).first()
    if not quote:
        raise HTTPException(status_code=404, detail="ההצעה לא נמצאה")
    if quote.status == "converted":
        raise HTTPException(status_code=400, detail="ההצעה כבר הומרה למשקיע")
    if svc.normalize_quote_status(quote.status) != "approved":
        raise HTTPException(
            status_code=400,
            detail="יש לאשר את ההצעה לפני קליטת המשקיע ופתיחת המסלול",
        )

    start_date = payload.start_date or quote.start_date
    if start_date is None:
        raise HTTPException(status_code=400, detail="יש לבחור תאריך התחלת מסלול")
    username_raw = (payload.username or quote.access_username or "").strip()
    password = (payload.password or quote.access_password or "").strip()
    try:
        username = auth_svc.validate_username(username_raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="הסיסמה חייבת להכיל לפחות 8 תווים")
    taken = db.query(User).filter(User.username == username).first()
    if taken:
        raise HTTPException(
            status_code=400,
            detail=f"שם המשתמש {username} כבר תפוס — בחרו שם אחר",
        )

    investor = Investor(
        name=quote.prospect_name,
        phone=payload.phone or quote.phone,
        notes=payload.notes or quote.notes,
    )
    db.add(investor)
    db.flush()

    from app.models.investments import PlanNotice
    from app.services import agreement_service
    requested = payload.notice_requested_on or svc.israel_today()
    if requested > svc.israel_today():
        db.rollback()
        raise HTTPException(status_code=409, detail="מועד הבקשה אינו יכול להיות בעתיד")
    notice = PlanNotice(investor_id=investor.id, purpose="new", requested_on=requested, actor_user_id=user.id)
    db.add(notice); db.flush()
    quote.status = "converted"
    quote.converted_investor_id = investor.id
    quote.start_date = start_date
    quote.access_username = username
    quote.access_password = password
    try:
        auth_svc.ensure_user_for_investor(
            db,
            investor,
            username=username,
            email=payload.email,
            password=password,
        )
        agreement, token = agreement_service.issue(db, investor_id=investor.id, kind="open", actor_id=user.id, notice_id=notice.id,
            data={"investor_id": investor.id, "principal": quote.principal, "additional_funds": quote.principal,
                  "plan_type": quote.plan_type or "monthly", "monthly_rate_percent": quote.monthly_rate_percent,
                  "savings_rate_percent": quote.savings_rate_percent or 0, "manager_fee_percent": quote.manager_fee_percent,
                  "manager_savings_rate_percent": 0, "start_date": start_date, "duration_months": quote.duration_months})
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="לא ניתן להוסיף את המשקיע — בדקו שם משתמש, סיסמה ותאריך התחלה",
        ) from exc

    from app.services import activity_service as activity_svc

    activity_svc.log_activity(
        db,
        kind="quote_converted",
        title=f"משקיע חדש מקליטת הצעה · {investor.name}",
        body=f"הוכן הסכם הממתין לחתימת המשקיע · משתמש {username}",
        severity="success",
        actor=user,
        investor_id=investor.id,
        investor_name=investor.name,
        entity_type="quote",
        entity_id=quote.id,
        href="/investors",
        commit=True,
    )
    return {**agreement_service.serialize(agreement), "token": token}
