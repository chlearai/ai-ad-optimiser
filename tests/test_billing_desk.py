"""Run separately with python -m unittest discover -s tests -p test_billing_desk.py."""
from datetime import date
from types import SimpleNamespace
import unittest
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.db.database import Base, get_db
from backend.db.revenueops_models import RevClient, RevInvoice, RevPayment
from backend.routes import billing_desk, revenueops
from backend.routes.auth import get_current_user_required


class BillingTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        sessions = sessionmaker(bind=engine)
        with sessions() as db:
            db.add(RevClient(client_name="Example"))
            db.add(RevInvoice(client_id=1, invoice_date="2024-01-01", invoice_number="OLD", invoice_amount=500,
                              outstanding_amount=300, invoice_status="invoice_raised"))
            db.add(RevPayment(invoice_id=1, client_id=1, amount=200, payment_date="2024-01-04"))
            db.commit()
        app = FastAPI()
        app.include_router(revenueops.router)
        app.include_router(billing_desk.router)
        self.user = SimpleNamespace(id=1,role="admin",rev_role=None,access_revenueops=True,
                                    assigned_account_ids=lambda: [])
        app.dependency_overrides[get_current_user_required] = lambda: self.user

        def db_session():
            with sessions() as session:
                yield session
        app.dependency_overrides[get_db] = db_session
        self.api = TestClient(app)
        self.addCleanup(self.api.close)
        self.base = "/api/revenueops/desk"
        self.link("Unassigned","Both")
        for name in ("CHLEAR","Sakha"):
            self.post("/profiles/"+name, dict(name=name,address="Test",prefix=name[:2].upper(),next_number=1),method="PUT")

    def post(self,path,data,code=200,method="POST"):
        res = self.api.request(method,self.base+path,json=data)
        self.assertEqual(res.status_code,code,res.text)
        return res.json()

    def link(self,before,after):
        res=self.api.put("/api/revenueops/billing-companies",json=[dict(id=1,previous=before,company=after)])
        self.assertEqual(res.status_code,200,res.text)

    def read(self):
        res=self.api.get(self.base)
        self.assertEqual(res.status_code,200,res.text)
        return res.json()

    def bill(self,company="Sakha"):
        return dict(company=company,version=1,request_id=str(uuid4()),client_id=1,issued="2025-01-31",
                    due="2025-02-28",buyer="Test",pricing="user" if company=="Sakha" else "service",
                    lines=[dict(description="Fee",qty=3,paise=19999)],tax_bps=1800,monthly=True)

    def test_history_and_independent_series(self):
        initial=self.read()
        bill=self.bill()
        self.post("/issue",bill)
        self.post("/issue",bill,409)
        self.post("/issue",self.bill("CHLEAR"))
        self.link("Both","CHLEAR")
        current=self.read()
        self.assertEqual(current["invoices"][-1],initial["invoices"][0])
        self.assertEqual(current["payments"],initial["payments"])
        self.assertEqual(current["payments"][0]["company"],"Unassigned")
        self.assertEqual([i["invoice_number"] for i in current["invoices"]],["CH000001","SA000001","OLD"])
        self.assertEqual(current["invoices"][1]["company"],"Sakha")
        self.assertEqual(current["invoices"][1]["snapshot"]["next_date"],"2025-02-28")
        self.assertEqual(current["invoices"][1]["invoice_amount"],707.96)
        self.post("/issue",self.bill(),403)

    def test_receipts(self):
        result=self.post("/issue",self.bill())
        pay=dict(company="Sakha",invoice_id=result["id"],request_id=str(uuid4()),paise=2000,
                 received="2025-02-04",mode="upi",reference="p1")
        self.post("/receipts",dict(pay,company="CHLEAR"),403)
        self.post("/receipts",pay)
        self.post("/receipts",pay,409)
        self.assertEqual(self.read()["invoices"][0]["outstanding_amount"],687.96)
        self.post("/receipts",dict(pay,paise=68797,reference="p2"),422)
        self.post("/receipts",dict(pay,paise=68796,reference="p2",request_id=str(uuid4())))
        self.assertEqual(self.read()["invoices"][0]["payment_status"],"paid")

    def test_renew_once(self):
        first=self.post("/issue",self.bill())
        renewal=dict(self.bill(),version=2,issued="2025-02-28",renewal_of=first["id"])
        self.post("/issue",renewal)
        self.post("/issue",dict(renewal,version=3,request_id=str(uuid4())),409)
        self.assertEqual(self.read()["profiles"]["Sakha"]["next_number"],3)

    def test_roles_and_validation(self):
        self.post("/issue",dict(self.bill(),pricing="company"),422)
        self.user.role="user"
        self.assertEqual(self.api.get(self.base).status_code,403)
        self.user.rev_role="finance"
        self.assertEqual(self.read()["invoices"],[])
        self.post("/issue",self.bill(),403)
