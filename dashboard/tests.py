from datetime import timedelta
from decimal import Decimal
import json

from django.test import TestCase, Client as TestClient
from django.utils import timezone

from contracts.models import (
    Client, Contract, ContractItem, WorkOrder, WODetail, Invoice,
)


class DashboardAPITest(TestCase):
    def setUp(self):
        self.http = TestClient()
        client = Client.objects.create(name="Acme Corp")
        today = timezone.now().date()
        self.contract = Contract.objects.create(
            name="Bridge Rehab",
            client=client,
            contract_number="C-2025-010",
            start_date=today - timedelta(days=30),
            end_date=today + timedelta(days=90),
            total_value=Decimal("200000"),
            status="active",
        )
        item = ContractItem.objects.create(
            contract=self.contract,
            description="Rebar",
            unit="kg",
            budgeted_qty=Decimal("5000"),
            unit_price=Decimal("10.00"),
            item_number="2.1",
        )
        wo = WorkOrder.objects.create(
            contract=self.contract,
            wo_number="010",
            status="in_progress",
        )
        WODetail.objects.create(
            work_order=wo,
            contract_item=item,
            qty=Decimal("2500"),
            approved=True,
            date_performed=today - timedelta(days=2),
        )

    def test_dashboard_page_loads(self):
        resp = self.http.get("/dashboard/")
        self.assertEqual(resp.status_code, 200)

    def test_contracts_api(self):
        resp = self.http.get("/dashboard/api/contracts/")
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content)
        self.assertEqual(len(data["contracts"]), 1)
        card = data["contracts"][0]
        self.assertEqual(card["name"], "Bridge Rehab")
        self.assertEqual(card["client"], "Acme Corp")
        self.assertIn(card["rag"], ["green", "yellow", "red"])
        self.assertGreater(card["pct_complete"], 0)

    def test_rag_overrun_is_red(self):
        item = self.contract.items.first()
        wo = self.contract.work_orders.first()
        WODetail.objects.create(
            work_order=wo,
            contract_item=item,
            qty=Decimal("3000"),
            approved=True,
        )
        resp = self.http.get("/dashboard/api/contracts/")
        data = json.loads(resp.content)
        self.assertEqual(data["contracts"][0]["rag"], "red")

    def test_alerts_api(self):
        resp = self.http.get("/dashboard/api/alerts/")
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content)
        self.assertIsInstance(data["alerts"], list)
