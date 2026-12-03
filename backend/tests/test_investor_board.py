"""Investor board: an investor's own money in one view — consistent, private, read-only."""
import re
import unittest
from datetime import date, datetime
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.investments import router as investments_router
from app.db.investment_base import InvestmentBase
from app.db.investment_session import get_investment_db
from app.models.auth import User
from app.models.investments import Investor, InvestmentPlan, Payment
from app.security.auth import get_current_user
from app.services import investment_service as svc

TODAY = date(2026, 12, 3)
BOARD = "/api/v1/investments/investor-board"
# Any key or value that belongs to the manager's share must never reach the investor.
MANAGER_TRACES = re.compile(r"manager|breakdown|private_terms|4780|5220|4\.78|5\.22")


class InvestorBoardTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        InvestmentBase.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, expire_on_commit=False)()
        shell = Investor(name="מנהל מערכת", is_manager=True)
        self.dana = Investor(name="Synthetic Dana")
        self.noa = Investor(name="Synthetic Noa")
        self.db.add_all([shell, self.dana, self.noa]); self.db.flush()
        self.admin = User(username="admin", role="manager", investor_id=shell.id)
        self.dana_user = User(username="dana", role="investor", investor_id=self.dana.id)
        self.noa_user = User(username="noa", role="investor", investor_id=self.noa.id)
        self.db.add_all([self.admin, self.dana_user, self.noa_user])

        # Dana: an active hybrid plan (3% cash + 2% savings), two months paid ...
        self.plan = InvestmentPlan(investor_id=self.dana.id, principal=100000, accrual_principal=100000,
                                   plan_type="hybrid", monthly_rate_percent=3, savings_rate_percent=2,
                                   manager_fee_percent=4.78, manager_savings_rate_percent=5.22,
                                   manager_savings_start_date=date(2026, 10, 10), start_date=date(2026, 10, 10),
                                   first_payment_date=date(2026, 11, 10), duration_months=12)
        self.db.add(self.plan); self.db.flush()
        for month in range(1, 13):
            due = svc.add_months(date(2026, 11, 10), month - 1)
            paid = month <= 2
            self.db.add(Payment(plan_id=self.plan.id, investor_id=self.dana.id, month_number=month, due_date=due,
                                investor_amount=3000, manager_amount=4780,
                                status="paid" if paid else "scheduled",
                                paid_at=datetime(due.year, due.month, due.day, 9, 0) if paid else None))
        # ... and an earlier, completed plan whose cash still counts as "received to date".
        old = InvestmentPlan(investor_id=self.dana.id, principal=40000, accrual_principal=40000, plan_type="monthly",
                             monthly_rate_percent=5, manager_fee_percent=5, start_date=date(2025, 10, 1),
                             duration_months=12, status="completed", closed_on=date(2026, 10, 1))
        self.db.add(old); self.db.flush()
        for month, paid_on in enumerate((date(2025, 11, 1), date(2025, 12, 1), date(2026, 1, 1)), start=1):
            self.db.add(Payment(plan_id=old.id, investor_id=self.dana.id, month_number=month, due_date=paid_on,
                                investor_amount=2000, manager_amount=2000, status="paid",
                                paid_at=datetime(paid_on.year, paid_on.month, paid_on.day, 9, 0)))

        # Noa: cash only; one payment waits for her confirmation.
        noa_plan = InvestmentPlan(investor_id=self.noa.id, principal=50000, accrual_principal=50000,
                                  plan_type="monthly", monthly_rate_percent=4, manager_fee_percent=1,
                                  start_date=date(2026, 9, 15), duration_months=12)
        self.db.add(noa_plan); self.db.flush()
        for month in range(1, 13):
            due = svc.add_months(date(2026, 10, 15), month - 1)
            status = "paid" if month == 1 else "awaiting_confirmation" if month == 2 else "scheduled"
            self.db.add(Payment(plan_id=noa_plan.id, investor_id=self.noa.id, month_number=month, due_date=due,
                                investor_amount=2000, manager_amount=500, status=status,
                                paid_at=datetime(2026, 10, 15, 9, 0) if month == 1 else None))
        self.db.commit()

        self.current = self.dana_user
        app = FastAPI(); app.include_router(investments_router)
        app.dependency_overrides[get_current_user] = lambda: self.current
        app.dependency_overrides[get_investment_db] = lambda: self.db
        self.client = TestClient(app)
        self.clock = patch.object(svc, "israel_today", return_value=TODAY); self.clock.start()

    def tearDown(self):
        self.clock.stop(); self.client.close(); self.db.close(); self.engine.dispose()

    def board(self, **params):
        response = self.client.get(BOARD, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_numbers_match_the_home_dashboard_and_add_up(self):
        board = self.board()
        dash = self.client.get("/api/v1/investments/dashboard").json()
        self.assertEqual(board["investor_name"], "Synthetic Dana")
        self.assertEqual(board["principal"], dash["total_principal"])
        self.assertEqual(board["monthly"], {"cash": dash["monthly_cash_payouts"],
                                            "savings": dash["monthly_savings_accruals"], "total": 5000.0})
        self.assertEqual(board["monthly"]["cash"], 3000.0)
        self.assertEqual(board["monthly"]["savings"], 2000.0)
        # Received to date: every paid payment, the completed plan included.
        self.assertEqual(board["to_date"]["cash"], dash["lifetime_investor_paid"])
        self.assertEqual(board["to_date"]["cash"], 12000.0)
        self.assertEqual(board["this_year"]["cash"], dash["ytd_investor_paid"])
        self.assertEqual(board["to_date"]["savings"], dash["current_savings_total"])
        self.assertEqual(board["to_date"]["savings"], 2000.0)   # one full month since Oct 10
        self.assertEqual(board["at_end"]["savings"], dash["projected_savings_total"])
        self.assertEqual(board["at_end"]["savings"], 24000.0)
        self.assertEqual(board["remaining"], {"cash": 30000.0, "savings": 22000.0, "total": 52000.0})
        self.assertEqual(board["at_end"], {"cash": 42000.0, "savings": 24000.0, "total": 66000.0})
        self.assertEqual(board["end_date"], "2027-10-10")

        plan = board["plans"][0]
        self.assertEqual(len(board["plans"]), 1)
        self.assertEqual(plan["rates"], {"cash": 3.0, "savings": 2.0})
        self.assertEqual(plan["months_elapsed"], 1)
        self.assertEqual(plan["to_date"]["cash"], 6000.0)
        self.assertEqual(board["earlier_plans"], {"count": 1, "cash": 6000.0})
        # The parts add up to the whole.
        self.assertEqual(plan["to_date"]["cash"] + board["earlier_plans"]["cash"], board["to_date"]["cash"])
        for part in ("monthly", "remaining"):
            self.assertEqual(plan[part], board[part])
        self.assertEqual(plan["at_end"]["savings"], board["at_end"]["savings"])

        self.assertEqual(board["next_payment"]["due_date"], "2027-01-10")
        self.assertEqual(board["next_payment"]["amount"], 3000.0)
        self.assertEqual(len(board["schedule"]), 12)
        self.assertEqual([r["status"] for r in board["schedule"][:3]], ["paid", "paid", "scheduled"])

    def test_payment_waiting_for_confirmation_comes_first(self):
        self.current = self.noa_user
        board = self.board()
        self.assertEqual(board["next_payment"]["status"], "awaiting_confirmation")
        self.assertEqual(board["next_payment"]["month_number"], 2)
        self.assertEqual(board["monthly"], {"cash": 2000.0, "savings": 0.0, "total": 2000.0})
        self.assertEqual(board["to_date"]["cash"], 2000.0)
        self.assertEqual(board["remaining"]["cash"], 22000.0)   # the awaiting payment + ten scheduled

    def test_investor_sees_only_their_own_board_and_never_the_manager_share(self):
        response = self.client.get(BOARD)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(MANAGER_TRACES.search(response.text), MANAGER_TRACES.search(response.text))
        self.assertNotIn("Synthetic Noa", response.text)
        # Asking for another investor's board is refused, not silently answered.
        other = self.client.get(BOARD, params={"investor_id": self.noa.id})
        self.assertEqual(other.status_code, 403)
        self.assertNotIn("Synthetic Noa", other.text)

    def test_admin_can_open_any_investor_board_to_see_what_they_see(self):
        self.current = self.admin
        self.assertEqual(self.board(investor_id=self.noa.id)["investor_name"], "Synthetic Noa")
        self.assertEqual(self.client.get(BOARD).status_code, 400)
        self.assertEqual(self.client.get(BOARD, params={"investor_id": 9999}).status_code, 404)

    def test_board_reads_only(self):
        def snapshot():
            self.db.expire_all()
            return ([(p.id, p.status, p.investor_amount, p.manager_amount, p.paid_at) for p in
                     self.db.query(Payment).order_by(Payment.id)],
                    [(p.id, p.status, p.principal, p.closed_on) for p in self.db.query(InvestmentPlan).order_by(InvestmentPlan.id)])
        before = snapshot()
        self.board()
        self.current = self.admin
        self.board(investor_id=self.noa.id)
        self.assertEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
