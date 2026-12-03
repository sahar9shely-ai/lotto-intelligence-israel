"""Manager income breakdown: four streams per plan, consistent with the existing board."""
import unittest
from datetime import date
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


class ManagerIncomeBreakdownTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        InvestmentBase.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, expire_on_commit=False)()
        shell = Investor(name="מנהל מערכת", is_manager=True)
        self.dana = Investor(name="Synthetic Dana")
        self.own = Investor(name="Synthetic Owner")
        self.db.add_all([shell, self.dana, self.own]); self.db.flush()
        self.admin = User(username="admin", role="manager", investor_id=shell.id)
        self.db.add_all([self.admin, User(username="sahar", role="investor", investor_id=self.own.id),
                         User(username="dana", role="investor", investor_id=self.dana.id)])
        self.plan = self.hybrid(self.dana, 100000, paid_months=2)
        self.own_plan = self.hybrid(self.own, 50000, paid_months=1)
        # A closed older plan: its manager cash stays in "received to date".
        old = InvestmentPlan(investor_id=self.dana.id, principal=40000, accrual_principal=40000, plan_type="monthly",
                             monthly_rate_percent=5, manager_fee_percent=5, start_date=date(2025, 10, 1),
                             duration_months=12, status="completed", closed_on=date(2026, 10, 1))
        self.db.add(old); self.db.flush()
        for month in range(1, 4):
            self.db.add(Payment(plan_id=old.id, investor_id=self.dana.id, month_number=month,
                                due_date=date(2025, 10 + month, 1) if month < 3 else date(2026, 1, 1),
                                investor_amount=2000, manager_amount=2000, status="paid"))
        self.db.commit()
        app = FastAPI(); app.include_router(investments_router)
        app.dependency_overrides[get_current_user] = lambda: self.admin
        app.dependency_overrides[get_investment_db] = lambda: self.db
        self.client = TestClient(app)
        self.clock = patch.object(svc, "israel_today", return_value=TODAY); self.clock.start()

    def tearDown(self):
        self.clock.stop(); self.client.close(); self.db.close(); self.engine.dispose()

    def hybrid(self, investor, principal, *, paid_months):
        plan = InvestmentPlan(investor_id=investor.id, principal=principal, accrual_principal=principal, plan_type="hybrid",
                              monthly_rate_percent=3, savings_rate_percent=2, manager_fee_percent=4.78,
                              manager_savings_rate_percent=5.22, manager_savings_start_date=date(2026, 10, 10),
                              start_date=date(2026, 10, 10), first_payment_date=date(2026, 11, 10), duration_months=12)
        self.db.add(plan); self.db.flush()
        for month in range(1, 13):
            due = svc.add_months(date(2026, 11, 10), month - 1)
            self.db.add(Payment(plan_id=plan.id, investor_id=investor.id, month_number=month, due_date=due,
                                investor_amount=svc.calc_monthly(principal, 3),
                                manager_amount=svc.calc_monthly(principal, 4.78),
                                status="paid" if month <= paid_months else "scheduled"))
        return plan

    def test_four_streams_per_plan_and_totals_match_the_existing_board(self):
        board = self.client.get("/api/v1/investments/manager-income").json()
        b = board["breakdown"]
        dana = next(r for r in b["investors"] if r["investor_name"] == "Synthetic Dana")
        plan = dana["plans"][0]
        self.assertEqual(plan["monthly"], {"investor_cash": 3000.0, "investor_savings": 2000.0,
                                           "manager_cash": 4780.0, "manager_savings": 5220.0})
        self.assertEqual(plan["monthly_total"], 15000.0)  # 3% + 2% + 4.78% + 5.22% of 100,000
        self.assertEqual(plan["months_elapsed"], 1)       # Oct 10 -> Dec 3: one full month
        self.assertEqual(plan["to_date"], {"investor_cash": 6000.0, "investor_savings": 2000.0,
                                           "manager_cash": 9560.0, "manager_savings": 5220.0})
        self.assertEqual(plan["at_end"], {"investor_cash": 36000.0, "investor_savings": 24000.0,
                                          "manager_cash": 57360.0, "manager_savings": 62640.0})
        self.assertEqual(plan["remaining"]["manager_cash"], 47800.0)
        self.assertEqual(plan["end_date"], "2027-10-10")
        self.assertEqual(dana["closed_plans"]["manager_cash"], 6000.0)
        # Consistency with the figures the board already showed (nothing recalculated differently).
        self.assertEqual(b["manager"]["monthly"]["cash"], board["monthly_fees_total"])
        self.assertEqual(b["manager"]["monthly"]["savings"], board["monthly_manager_savings_total"])
        self.assertEqual(b["manager"]["to_date"]["cash"], board["paid_manager_cash_total"])
        self.assertEqual(b["manager"]["to_date"]["savings"], board["accrued_manager_savings_total"])
        self.assertEqual(b["manager"]["at_end"]["total"],
                         round(b["manager"]["at_end"]["cash"] + b["manager"]["at_end"]["savings"], 2))
        # The personal portfolio is recognised by its login, not by its display name.
        own = next(r for r in b["investors"] if r["investor_name"] == "Synthetic Owner")
        self.assertTrue(own["is_personal"]); self.assertFalse(dana["is_personal"])
        self.assertEqual(b["personal"]["monthly"], {"cash": 1500.0, "savings": 1000.0, "total": 2500.0})

    def test_breakdown_reads_only(self):
        before = [(p.id, p.status, p.investor_amount, p.manager_amount) for p in self.db.query(Payment).order_by(Payment.id)]
        self.client.get("/api/v1/investments/manager-income")
        self.db.expire_all()
        after = [(p.id, p.status, p.investor_amount, p.manager_amount) for p in self.db.query(Payment).order_by(Payment.id)]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
