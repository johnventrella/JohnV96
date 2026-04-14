from datetime import date, timedelta
from decimal import Decimal
import json

from django.test import TestCase, Client as TestClient
from django.utils import timezone

from .models import (
    Client, Contract, ContractItem, WorkOrder, WODetail,
    Invoice, Locate, CrewMember, Timesheet, PreconDoc,
    DailyLog, WarrantyRiskScore, SubPerformanceLog,
)


class BaseTestCase(TestCase):
    """Shared setup for all test cases."""

    def setUp(self):
        self.http = TestClient()
        self.client_obj = Client.objects.create(name="Test Client Inc")
        today = timezone.now().date()
        self.contract = Contract.objects.create(
            name="Highway 407 Concrete",
            client=self.client_obj,
            contract_number="C-2025-001",
            start_date=today - timedelta(days=60),
            end_date=today + timedelta(days=60),
            total_value=Decimal("500000.00"),
            status="active",
        )
        self.item1 = ContractItem.objects.create(
            contract=self.contract,
            description="Concrete Sidewalk",
            unit="m3",
            budgeted_qty=Decimal("1000"),
            unit_price=Decimal("150.00"),
            item_number="1.1",
        )
        self.item2 = ContractItem.objects.create(
            contract=self.contract,
            description="Asphalt Paving",
            unit="m2",
            budgeted_qty=Decimal("500"),
            unit_price=Decimal("80.00"),
            item_number="1.2",
        )
        self.wo1 = WorkOrder.objects.create(
            contract=self.contract,
            wo_number="001",
            description="Main sidewalk pour",
            status="in_progress",
            location="Station 5+000",
        )
        self.wo2 = WorkOrder.objects.create(
            contract=self.contract,
            wo_number="002",
            description="Paving section A",
            status="complete",
            location="Station 6+000",
        )
        WODetail.objects.create(
            work_order=self.wo1,
            contract_item=self.item1,
            qty=Decimal("400"),
            approved=True,
            date_performed=today - timedelta(days=5),
        )
        WODetail.objects.create(
            work_order=self.wo2,
            contract_item=self.item2,
            qty=Decimal("200"),
            approved=True,
            date_performed=today - timedelta(days=3),
        )
        Invoice.objects.create(
            contract=self.contract,
            invoice_number="INV-001",
            date=today - timedelta(days=10),
            amount=Decimal("60000"),
            holdback_amount=Decimal("6000"),
            status="approved",
        )
        self.crew1 = CrewMember.objects.create(name="Mike Johnson", role="Foreman", hourly_rate=75)
        self.crew2 = CrewMember.objects.create(name="Sarah Lee", role="Labourer")
        Timesheet.objects.create(
            contract=self.contract,
            crew_member=self.crew1,
            date=today,
            hours=Decimal("8"),
        )
        Timesheet.objects.create(
            contract=self.contract,
            crew_member=self.crew2,
            date=today,
            hours=Decimal("10"),
        )
        self.locate = Locate.objects.create(
            contract=self.contract,
            work_order=self.wo1,
            ticket_number="LOC-12345",
            request_date=today - timedelta(days=10),
            expiry_date=today + timedelta(days=3),
            status="active",
        )


# ===== Phase 1 Tests =====

class ContractDashboardViewTest(BaseTestCase):
    def test_dashboard_renders(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.contract.name)


class QuantityProgressTest(BaseTestCase):
    def test_qty_progress_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/quantity-progress/")
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content)
        self.assertEqual(len(data["rows"]), 2)
        row1 = next(r for r in data["rows"] if r["item_number"] == "1.1")
        self.assertEqual(row1["budgeted_qty"], 1000.0)
        self.assertEqual(row1["invoiced_qty"], 400.0)
        self.assertEqual(row1["pct_complete"], 40.0)
        self.assertFalse(row1["overrun"])

    def test_overrun_detection(self):
        WODetail.objects.create(
            work_order=self.wo1,
            contract_item=self.item1,
            qty=Decimal("700"),
            approved=True,
        )
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/quantity-progress/")
        data = json.loads(resp.content)
        row1 = next(r for r in data["rows"] if r["item_number"] == "1.1")
        self.assertTrue(row1["overrun"])
        self.assertGreater(row1["pct_complete"], 100)


class FinancialSummaryTest(BaseTestCase):
    def test_financial_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/financial-summary/")
        data = json.loads(resp.content)
        self.assertEqual(data["total_value"], 500000.0)
        self.assertEqual(data["total_invoiced"], 60000.0)
        self.assertGreater(data["estimated_cost"], 0)
        self.assertEqual(data["holdback_outstanding"], 6000.0)


class WOStatusTest(BaseTestCase):
    def test_wo_status_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/wo-status/")
        data = json.loads(resp.content)
        self.assertEqual(data["counts"]["in_progress"], 1)
        self.assertEqual(data["counts"]["complete"], 1)

    def test_wo_list_filter(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/wo-list/?status=complete")
        data = json.loads(resp.content)
        self.assertEqual(len(data["work_orders"]), 1)
        self.assertEqual(data["work_orders"][0]["wo_number"], "002")


class LocateStatusTest(BaseTestCase):
    def test_locate_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/locate-status/")
        data = json.loads(resp.content)
        self.assertGreaterEqual(data["active"], 0)
        self.assertIn("expired_with_open_wo", data)

    def test_expired_locate_with_open_wo(self):
        Locate.objects.create(
            contract=self.contract,
            work_order=self.wo1,
            ticket_number="LOC-EXPIRED",
            request_date=timezone.now().date() - timedelta(days=20),
            expiry_date=timezone.now().date() - timedelta(days=1),
            status="active",
        )
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/locate-status/")
        data = json.loads(resp.content)
        self.assertTrue(data["expired_with_open_wo"])


class CrewUtilizationTest(BaseTestCase):
    def test_crew_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/crew-utilization/")
        data = json.loads(resp.content)
        self.assertEqual(len(data["rows"]), 2)
        names = {r["name"] for r in data["rows"]}
        self.assertIn("Mike Johnson", names)


# ===== Phase 2 Tests =====

class OperationsDashboardTest(BaseTestCase):
    def test_dashboard_renders(self):
        resp = self.http.get("/dashboard/")
        self.assertEqual(resp.status_code, 200)

    def test_contracts_api(self):
        resp = self.http.get("/dashboard/api/contracts/")
        data = json.loads(resp.content)
        self.assertEqual(len(data["contracts"]), 1)
        card = data["contracts"][0]
        self.assertEqual(card["name"], "Highway 407 Concrete")
        self.assertIn(card["rag"], ["green", "yellow", "red"])


# ===== Phase 3 Tests =====

class DailyReportTest(BaseTestCase):
    def test_daily_report_renders(self):
        today = timezone.now().date()
        resp = self.http.get(f"/contracts/{self.contract.pk}/daily-report/?date={today}")
        self.assertEqual(resp.status_code, 200)

    def test_save_daily_log(self):
        today = timezone.now().date()
        resp = self.http.post(
            f"/contracts/{self.contract.pk}/daily-report/save-log/",
            {"date": str(today), "weather": "Sunny 20C", "notes": "Good day"},
        )
        self.assertEqual(resp.status_code, 302)
        log = DailyLog.objects.get(contract=self.contract, date=today)
        self.assertEqual(log.weather, "Sunny 20C")

    def test_daily_report_text(self):
        today = timezone.now().date()
        resp = self.http.get(f"/contracts/{self.contract.pk}/daily-report/text/?date={today}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/plain")
        self.assertIn("DAILY PRODUCTION REPORT", resp.content.decode())

    def test_daily_report_pdf(self):
        today = timezone.now().date()
        resp = self.http.get(f"/contracts/{self.contract.pk}/daily-report/pdf/?date={today}")
        self.assertEqual(resp.status_code, 200)
        # Either PDF or HTML fallback
        self.assertIn(resp["Content-Type"], ["application/pdf", "text/html"])


# ===== Phase 4 Tests =====

class AlertsAPITest(BaseTestCase):
    def test_alerts_api(self):
        resp = self.http.get("/dashboard/api/alerts/")
        data = json.loads(resp.content)
        self.assertIsInstance(data["alerts"], list)

    def test_stalled_wo_alert(self):
        # Create a WO with no recent timesheets
        wo = WorkOrder.objects.create(
            contract=self.contract,
            wo_number="003",
            status="open",
        )
        resp = self.http.get("/dashboard/api/alerts/")
        data = json.loads(resp.content)
        stalled = [a for a in data["alerts"] if a["type"] == "stalled_work"]
        wo_nums = [a["message"] for a in stalled]
        self.assertTrue(any("003" in m for m in wo_nums))


class CheckAlertsCommandTest(BaseTestCase):
    def test_command_runs(self):
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        call_command("check_alerts", stdout=out)
        output = out.getvalue()
        # Should produce some output without error
        self.assertIsInstance(output, str)


# ===== Phase 5 Tests =====

class ForecastTest(BaseTestCase):
    def test_forecast_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/forecast/")
        data = json.loads(resp.content)
        self.assertIn("pct_complete", data)

    def test_forecast_with_recent_work(self):
        today = timezone.now().date()
        for i in range(7):
            WODetail.objects.create(
                work_order=self.wo1,
                contract_item=self.item1,
                qty=Decimal("10"),
                approved=True,
                date_performed=today - timedelta(days=i),
            )
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/forecast/")
        data = json.loads(resp.content)
        self.assertIsNotNone(data.get("forecast_date"))


class LabourBurnTest(BaseTestCase):
    def test_labour_burn_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/labour-burn/")
        data = json.loads(resp.content)
        self.assertGreater(data["total_hours"], 0)
        self.assertGreater(data["total_cost_to_date"], 0)


class WarrantyRiskTest(BaseTestCase):
    def test_warranty_risk_api_empty(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/warranty-risk/")
        data = json.loads(resp.content)
        self.assertEqual(data["rows"], [])

    def test_warranty_risk_with_concrete(self):
        wo = WorkOrder.objects.create(
            contract=self.contract,
            wo_number="WO-CONCRETE",
            status="complete",
        )
        WODetail.objects.create(
            work_order=wo,
            contract_item=self.item1,
            qty=Decimal("50"),
            approved=True,
            is_concrete=True,
            date_performed=date(2025, 1, 15),  # January = winter
            air_content=Decimal("2.0"),         # Out of range (target 4-7%)
            wcm_ratio=Decimal("0.50"),          # High (target <0.45)
            inspector_present=False,
            cylinder_breaks_passing=False,
        )
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/warranty-risk/")
        data = json.loads(resp.content)
        self.assertEqual(len(data["rows"]), 1)
        # winter(+30) + air_out(+20) + wcm_high(+15) + no_inspector(+10) + breaks_fail(+25) = 100
        self.assertEqual(data["rows"][0]["score"], 100)

    def test_warranty_risk_pdf(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/warranty-risk/pdf/")
        self.assertEqual(resp.status_code, 200)


class SubPerformanceTest(BaseTestCase):
    def test_sub_perf_api(self):
        resp = self.http.get(f"/contracts/{self.contract.pk}/dashboard/api/sub-performance/")
        data = json.loads(resp.content)
        self.assertEqual(data["rows"], [])

    def test_create_sub_log(self):
        resp = self.http.post(
            f"/contracts/{self.contract.pk}/sub-performance/create/",
            {
                "sub_name": "RS Construction",
                "date": "2025-06-01",
                "flag_type": "price_dispute",
                "notes": "Disputed unit rates",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(SubPerformanceLog.objects.count(), 1)

    def test_delete_sub_log(self):
        log = SubPerformanceLog.objects.create(
            contract=self.contract,
            sub_name="Test Sub",
            date=timezone.now().date(),
            flag_type="delay",
        )
        resp = self.http.post(f"/contracts/sub-performance/{log.pk}/delete/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(SubPerformanceLog.objects.count(), 0)

    def test_sub_summary_page(self):
        SubPerformanceLog.objects.create(
            contract=self.contract,
            sub_name="RS Construction",
            date=timezone.now().date(),
            flag_type="price_dispute",
        )
        resp = self.http.get("/contracts/sub-performance-summary/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "RS Construction")


class CrewMemberRateTest(TestCase):
    def test_custom_rate(self):
        cm = CrewMember(name="Test", hourly_rate=Decimal("85.00"))
        self.assertEqual(cm.get_rate(), Decimal("85.00"))

    def test_fallback_rate(self):
        cm = CrewMember(name="Test", hourly_rate=None)
        self.assertEqual(cm.get_rate(), 65.00)
