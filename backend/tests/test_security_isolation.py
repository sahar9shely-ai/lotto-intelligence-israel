"""Security sweep: no account other than the admin can see another investor's book
or the manager's data. Walks every API route of the real app with real tokens.

* Unauthenticated: every non-public route answers 401.
* A manager-role account that is not the admin: every route answers 403.
* Investor A: every manager/admin route answers 403; every route that addresses
  investor B's records answers 403/404 and changes nothing; every response A gets
  contains none of B's identity and none of the manager's private fields.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.db.investment_session import InvestmentSessionLocal
from app.main import app
from app.models.auth import ActivityEvent, User
from app.models.investments import (
    InvestmentPlan, InvestmentTopupRequest, Investor, Payment, PlanAgreement, PlanNotice, Quote, WalletEntry,
)
from app.security import auth as A
from app.security.auth import create_access_token, hash_password
from app.services import agreement_service, investment_service as svc, wallet_service

PUBLIC = {
    "/health", "/", "/{full_path:path}", "/api/v1/auth/login", "/api/v1/auth/request-password-reset",
    "/api/v1/investments/agreement-public/read", "/api/v1/investments/agreement-public/sign",
}
LEGACY_PREFIXES = ("/api/v1/draws", "/api/v1/stats", "/api/v1/import", "/api/v1/admin/stats", "/api/v1/goturs")

# Fields that belong to the manager's private book and must never reach an investor.
MANAGER_FIELDS = re.compile(
    r'"(manager_fee_percent|manager_amount|monthly_manager_fee|monthly_manager_fees|monthly_manager_savings|'
    r'manager_savings_rate_percent|manager_savings_start_date|accrued_manager_savings|paid_manager_total|'
    r'paid_manager|planned_manager|total_manager_fee|ytd_manager_earned|lifetime_manager_earned|'
    r'monthly_manager_total|offered_management_fee_percent|breakdown|private_terms)"'
)


def _level(route: APIRoute) -> str:
    def walk(dep):
        found = set()
        for d in dep.dependencies:
            if d.call is A.require_system_admin:
                found.add("admin")
            elif d.call is A.require_manager:
                found.add("manager")
            elif d.call is A.get_current_user:
                found.add("user")
            found |= walk(d)
        return found
    found = walk(route.dependant)
    return "admin" if "admin" in found else "manager" if "manager" in found else "user" if "user" in found else "public"


def _routes():
    for route in app.routes:
        if not isinstance(route, APIRoute) or route.path in PUBLIC or route.path.startswith(LEGACY_PREFIXES):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            yield method, route.path, _level(route)


@pytest.fixture(scope="module")
def world():
    db = InvestmentSessionLocal()
    today = svc.israel_today()

    def person(name, username, phone):
        inv = Investor(name=name, phone=phone)
        db.add(inv); db.flush()
        user = User(username=username, email=f"{username}@example.invalid", role="investor", investor_id=inv.id,
                    password_hash=hash_password("Synthetic-Pass-123"), must_reset_password=False, is_active=True,
                    access_password="Synthetic-Plaintext-" + username)
        db.add(user); db.flush()
        return inv, user

    alpha, alpha_user = person("Synthetic Alpha", "synthetic-alpha", "0500000001")
    beta, beta_user = person("Synthetic Beta", "synthetic-beta", "0500000002")
    rogue_inv = Investor(name="Synthetic Rogue", is_manager=True)
    db.add(rogue_inv); db.flush()
    rogue = User(username="synthetic-rogue", role="manager", investor_id=rogue_inv.id,
                 password_hash=hash_password("Synthetic-Pass-123"), must_reset_password=False, is_active=True)
    db.add(rogue); db.flush()

    plans = {}
    for inv in (alpha, beta):
        plan = InvestmentPlan(investor_id=inv.id, principal=50000, accrual_principal=50000, plan_type="hybrid",
                              monthly_rate_percent=3, savings_rate_percent=2, manager_fee_percent=4.78,
                              manager_savings_rate_percent=5.22, manager_savings_start_date=today - timedelta(days=60),
                              start_date=today - timedelta(days=60), duration_months=12)
        db.add(plan); db.flush()
        for month in range(1, 13):
            db.add(Payment(plan_id=plan.id, investor_id=inv.id, month_number=month,
                           due_date=svc.add_months(plan.start_date, month), investor_amount=1500, manager_amount=2390,
                           status="awaiting_confirmation" if month == 1 else "scheduled"))
        plans[inv.id] = plan
    db.flush()
    wallet_service.deposit(db, beta.id, 1000, "security-sweep-deposit", alpha_user.id)
    notice = PlanNotice(investor_id=beta.id, purpose="withdraw", requested_on=today, actor_user_id=alpha_user.id)
    db.add(notice); db.flush()
    db.add(InvestmentTopupRequest(investor_id=beta.id, amount=5000, status="pending"))
    db.add(Quote(prospect_name="Synthetic Beta", phone="0500000002", access_username="synthetic-beta",
                 principal=1000, manager_fee_percent=1, duration_months=12, status="pending"))
    db.commit()
    # A pending closing-style document addressed to Beta (an opening agreement on a fresh notice).
    open_notice = PlanNotice(investor_id=beta.id, purpose="renew", requested_on=today, actor_user_id=alpha_user.id)
    db.add(open_notice); db.flush()
    agreement = PlanAgreement(investor_id=beta.id, plan_id=plans[beta.id].id, kind="close", status="pending",
                              snapshot={"title": "Synthetic", "terms": {}, "clauses": [], "investor_name": "Synthetic Beta",
                                        "manager_name": "x", "notice_requested_on": str(today)},
                              private_terms={"manager_fee_percent": 4.78}, token_hash="f" * 64,
                              document_hash=agreement_service.digest({"x": 1}), expires_at=svc.utcnow() + timedelta(days=3),
                              actor_user_id=alpha_user.id, notice_id=open_notice.id)
    db.add(agreement)
    db.add(ActivityEvent(kind="payment_confirmed", title="Synthetic Beta event", investor_id=beta.id,
                         investor_name="Synthetic Beta", severity="info"))
    db.commit()

    def token(user):
        return {"Authorization": "Bearer " + create_access_token(user_id=user.id, role=user.role,
                                                                 investor_id=user.investor_id,
                                                                 password_hash=user.password_hash)}

    ids = {
        "investor_id": beta.id, "source_id": beta.id, "plan_id": plans[beta.id].id,
        "payment_id": db.query(Payment.id).filter_by(plan_id=plans[beta.id].id, month_number=1).scalar(),
        "agreement_id": agreement.id,
        "request_id": db.query(InvestmentTopupRequest.id).filter_by(investor_id=beta.id).scalar(),
        "quote_id": db.query(Quote.id).filter_by(prospect_name="Synthetic Beta").scalar(),
        "notice_id": notice.id,
        "entry_id": db.query(WalletEntry.id).filter_by(investor_id=beta.id).scalar(),
        "user_id": beta_user.id,
        "event_id": db.query(ActivityEvent.id).filter_by(investor_id=beta.id).scalar(),
        "alert_id": 1, "draw_id": 1, "lesson_id": "01-welcome", "asset": "video",
    }
    world = {
        "alpha": token(alpha_user), "beta_user": beta_user, "rogue": token(rogue), "ids": ids,
        "beta_name": beta.name, "beta_phone": beta.phone, "beta_username": beta_user.username,
        "beta_email": beta_user.email, "beta_id": beta.id,
    }
    db.close()
    with TestClient(app) as client:
        world["client"] = client
        yield world


def _fill(path: str, ids: dict) -> str:
    return re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: str(ids.get(m.group(1), 1)), path)


def _beta_snapshot(world) -> tuple:
    db = InvestmentSessionLocal()
    try:
        beta = db.get(Investor, world["beta_id"])
        payments = tuple((p.id, p.status, p.investor_amount) for p in db.query(Payment).filter_by(investor_id=beta.id).order_by(Payment.id))
        topups = tuple((t.id, t.status) for t in db.query(InvestmentTopupRequest).filter_by(investor_id=beta.id))
        agreements = tuple((a.id, a.status) for a in db.query(PlanAgreement).filter_by(investor_id=beta.id))
        notices = tuple((n.id, n.cancelled_at) for n in db.query(PlanNotice).filter_by(investor_id=beta.id))
        return (beta.name, beta.phone, beta.available_balance_cents, payments, topups, agreements, notices)
    finally:
        db.close()


def test_every_private_route_requires_login(world):
    client, ids = world["client"], world["ids"]
    leaks = []
    for method, path, _ in _routes():
        response = client.request(method, _fill(path, ids), json={})
        if response.status_code != 401:
            leaks.append((method, path, response.status_code))
    assert leaks == []


def test_manager_role_on_another_account_grants_nothing(world):
    client, ids = world["client"], world["ids"]
    leaks = []
    for method, path, _ in _routes():
        response = client.request(method, _fill(path, ids), json={}, headers=world["rogue"])
        if response.status_code != 403:
            leaks.append((method, path, response.status_code))
    assert leaks == []


def test_investor_cannot_reach_manager_routes_or_another_investor(world):
    client, ids = world["client"], world["ids"]
    before = _beta_snapshot(world)
    leaks = []
    ok_gets = []
    for method, path, level in _routes():
        url = _fill(path, ids)
        response = client.request(method, url, json={}, headers=world["alpha"])
        if level in {"manager", "admin"}:
            if response.status_code != 403:
                leaks.append(("not forbidden", method, path, response.status_code))
            continue
        addresses_beta = any(f"{{{key}" in path for key in ("investor_id", "source_id", "plan_id", "payment_id",
                                                             "agreement_id", "request_id", "quote_id", "notice_id",
                                                             "entry_id", "user_id"))
        if addresses_beta and response.status_code not in {401, 403, 404, 422}:
            leaks.append(("reached beta", method, path, response.status_code))
        text = response.text
        for secret in (world["beta_name"], world["beta_phone"], world["beta_username"], world["beta_email"]):
            if secret in text:
                leaks.append(("beta data in response", method, path, secret))
        if MANAGER_FIELDS.search(text):
            leaks.append(("manager field in response", method, path, MANAGER_FIELDS.search(text).group(1)))
        if "Synthetic-Plaintext-" in text:
            leaks.append(("plaintext password in response", method, path, ""))
        if method == "GET" and response.status_code == 200:
            ok_gets.append(path)
    assert leaks == []
    assert _beta_snapshot(world) == before  # nothing about Beta changed
    # The sweep must really exercise the investor's own data, not pass on errors.
    assert len(ok_gets) >= 12, ok_gets
    own = client.get("/api/v1/investments/investors", headers=world["alpha"]).json()
    assert [row["name"] for row in own] == ["Synthetic Alpha"]
    assert client.get("/api/v1/investments/plans", headers=world["alpha"]).json()[0]["principal"] == 50000


def test_investor_scoping_ignores_other_investor_ids_in_queries(world):
    client, ids = world["client"], world["ids"]
    beta = ids["investor_id"]
    for url in (f"/api/v1/investments/dashboard?investor_id={beta}", f"/api/v1/investments/plans?investor_id={beta}",
                f"/api/v1/investments/payments?investor_id={beta}", f"/api/v1/investments/documents?investor_id={beta}",
                f"/api/v1/investments/payment-report?year=2026&investor_id={beta}",
                f"/api/v1/investments/investment-requests?investor_id={beta}",
                f"/api/v1/investments/investor-board?investor_id={beta}",
                f"/api/v1/investments/payments?plan_id={ids['plan_id']}"):
        response = client.get(url, headers=world["alpha"])
        assert response.status_code in {200, 403}, (url, response.status_code)
        assert world["beta_name"] not in response.text, url
        assert not MANAGER_FIELDS.search(response.text), (url, MANAGER_FIELDS.search(response.text))
        if url.startswith("/api/v1/investments/payments?plan_id"):
            assert response.json() == [], "another investor's plan payments must not be listed"


def test_security_headers_and_no_store_on_api(world):
    response = world["client"].get("/api/v1/investments/dashboard", headers=world["alpha"])
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


def test_password_change_ends_other_sessions(world):
    client, beta_user = world["client"], world["beta_user"]
    old = {"Authorization": "Bearer " + create_access_token(user_id=beta_user.id, role="investor",
                                                            investor_id=beta_user.investor_id,
                                                            password_hash=beta_user.password_hash)}
    assert client.get("/api/v1/auth/me", headers=old).status_code == 200
    changed = client.post("/api/v1/auth/me/password", headers=old,
                          json={"current_password": "Synthetic-Pass-123", "new_password": "Synthetic-Pass-456"})
    assert changed.status_code == 200, changed.text
    fresh = {"Authorization": "Bearer " + changed.json()["access_token"]}
    assert client.get("/api/v1/auth/me", headers=old).status_code == 401   # the old session is over
    assert client.get("/api/v1/auth/me", headers=fresh).status_code == 200  # this session continues


def test_login_locks_after_repeated_wrong_passwords(world):
    client = world["client"]
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json={"username": "synthetic-alpha", "password": "wrong-password"}).status_code == 401
    locked = client.post("/api/v1/auth/login", json={"username": "synthetic-alpha", "password": "Synthetic-Pass-123"})
    assert locked.status_code == 403  # even the right password waits out the lock
    rogue = client.post("/api/v1/auth/login", json={"username": "synthetic-rogue", "password": "Synthetic-Pass-123"})
    assert rogue.status_code == 403


def test_no_new_manager_accounts(world):
    db = InvestmentSessionLocal()
    admin = db.query(User).filter_by(username="admin").first()
    if admin is None or not admin.password_hash:
        db.close()
        pytest.skip("seeded admin account not present")
    headers = {"Authorization": "Bearer " + create_access_token(user_id=admin.id, role=admin.role,
                                                                investor_id=admin.investor_id,
                                                                password_hash=admin.password_hash)}
    db.close()
    client = world["client"]
    created = client.post("/api/v1/auth/users", headers=headers,
                          json={"name": "Synthetic Second Manager", "username": "second-manager",
                                "password": "Synthetic-Pass-123", "role": "manager"})
    assert created.status_code == 403
    promoted = client.patch(f"/api/v1/auth/users/{world['ids']['user_id']}", headers=headers, json={"role": "manager"})
    assert promoted.status_code == 403
    flagged = client.post("/api/v1/investments/investors", headers=headers,
                          json={"name": "Synthetic Flagged", "is_manager": True})
    assert flagged.status_code == 403


def test_plaintext_password_is_erased_after_first_sign_in(world):
    from app.services import auth_service

    client = world["client"]
    db = InvestmentSessionLocal()
    try:
        inv = Investor(name="Synthetic Gamma")
        db.add(inv); db.flush()
        user = User(username="synthetic-gamma", email="synthetic-gamma@example.invalid", role="investor",
                    investor_id=inv.id, password_hash=hash_password("Synthetic-Pass-789"), must_reset_password=False,
                    is_active=True, access_password="Synthetic-Pass-789")
        db.add(user)
        quote = Quote(prospect_name="Synthetic Gamma", access_username="synthetic-gamma", access_password="Synthetic-Pass-789",
                      principal=1000, manager_fee_percent=1, duration_months=12, status="converted",
                      converted_investor_id=inv.id)
        never = Investor(name="Synthetic Delta")
        db.add_all([quote, never]); db.flush()
        waiting = User(username="synthetic-delta", email="synthetic-delta@example.invalid", role="investor",
                       investor_id=never.id, password_hash=hash_password("Synthetic-Pass-000"), is_active=True,
                       access_password="Synthetic-Pass-000")
        rejected = Quote(prospect_name="Synthetic Epsilon", access_password="Synthetic-Pass-111", principal=1,
                         manager_fee_percent=0, duration_months=12, status="rejected")
        db.add_all([waiting, rejected]); db.commit()
        user_id, quote_id, waiting_id, rejected_id = user.id, quote.id, waiting.id, rejected.id
    finally:
        db.close()

    signed_in = client.post("/api/v1/auth/login", json={"username": "synthetic-gamma", "password": "Synthetic-Pass-789"})
    assert signed_in.status_code == 200, signed_in.text
    db = InvestmentSessionLocal()
    try:
        assert db.get(User, user_id).access_password is None          # erased on first sign-in
        assert db.get(Quote, quote_id).access_password is None        # and on the quote it came from
        # Serialising the investor never restores it from anywhere.
        svc.serialize_investor(db.get(Investor, db.get(User, user_id).investor_id), db=db)
        db.commit()
        assert db.get(User, user_id).access_password is None
        # Cleanup: an account that never signed in keeps it (the admin may still send it);
        # a rejected quote loses it.
        auth_service.purge_used_plaintext_passwords(db)
        assert db.get(User, waiting_id).access_password == "Synthetic-Pass-000"
        assert db.get(Quote, rejected_id).access_password is None
    finally:
        db.close()


def test_cleanup_keeps_passwords_that_were_not_used_yet(world):
    """The startup cleanup clears only passwords that were already used to sign in."""
    from datetime import datetime

    from app.services import auth_service

    signed_in_at = datetime(2026, 11, 1, 9, 0)
    db = InvestmentSessionLocal()
    created = []
    try:
        zeta, eta = Investor(name="Synthetic Zeta"), Investor(name="Synthetic Eta")
        db.add_all([zeta, eta]); db.flush()
        # Signed in long ago, then the admin issued a new temporary password: keep it until used.
        reset = User(username="synthetic-zeta", email="synthetic-zeta@example.invalid", role="investor",
                     investor_id=zeta.id, is_active=True, access_password="Synthetic-Pass-222",
                     last_login_at=signed_in_at, password_set_at=signed_in_at + timedelta(days=3))
        # Signed in after the password was set: the copy is no longer needed.
        used = User(username="synthetic-eta", email="synthetic-eta@example.invalid", role="investor",
                    investor_id=eta.id, is_active=True, access_password="Synthetic-Pass-333",
                    last_login_at=signed_in_at + timedelta(days=3), password_set_at=signed_in_at)
        # An open quote keeps its login until it is converted and used.
        open_quote = Quote(prospect_name="Synthetic Theta", access_username="synthetic-theta",
                           access_password="Synthetic-Pass-444", principal=1, manager_fee_percent=0,
                           duration_months=12, status="pending")
        db.add_all([reset, used, open_quote]); db.commit()
        created = [reset, used, open_quote, zeta, eta]

        auth_service.purge_used_plaintext_passwords(db)
        db.expire_all()
        assert db.get(User, reset.id).access_password == "Synthetic-Pass-222"
        assert db.get(User, used.id).access_password is None
        assert db.get(Quote, open_quote.id).access_password == "Synthetic-Pass-444"
    finally:
        for row in created:
            db.delete(row)
        db.commit()
        db.close()
