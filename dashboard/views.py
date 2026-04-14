from datetime import timedelta, date
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum, Q, Count, F
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from contracts.models import (
    Contract, ContractItem, WorkOrder, WODetail, Invoice,
    Locate, Timesheet,
)


# ---------------------------------------------------------------------------
# Phase 2: Operations Dashboard (multi-contract overview)
# ---------------------------------------------------------------------------

def operations_dashboard(request):
    return render(request, "dashboard/operations_dashboard.html")


@require_GET
def api_dashboard_contracts(request):
    """Return all active contracts with summary stats for dashboard cards."""
    today = timezone.now().date()
    contracts = Contract.objects.filter(status="active").select_related("client")
    cards = []
    for c in contracts:
        # Compute % complete (weighted by contract item value)
        items = c.items.all()
        total_budgeted_value = sum(float(i.budgeted_qty * i.unit_price) for i in items)
        total_completed_value = 0.0
        has_overrun = False
        for item in items:
            completed_qty = float(
                item.wo_details.filter(approved=True).aggregate(
                    total=Coalesce(Sum("qty"), Decimal("0"))
                )["total"]
            )
            total_completed_value += completed_qty * float(item.unit_price)
            if item.budgeted_qty and completed_qty > float(item.budgeted_qty):
                has_overrun = True

        pct_complete = (
            total_completed_value / total_budgeted_value * 100
            if total_budgeted_value else 0
        )

        # RAG status
        rag = _compute_rag(c, pct_complete, has_overrun, today)

        # Uninvoiced work: approved WO qty * unit price vs total invoiced
        total_invoiced = float(
            c.invoices.aggregate(total=Coalesce(Sum("amount"), Decimal("0")))["total"]
        )
        uninvoiced = total_completed_value - total_invoiced
        uninvoiced_alert = uninvoiced > 0

        cards.append({
            "id": c.pk,
            "name": c.name,
            "client": c.client.name,
            "contract_number": c.contract_number,
            "start_date": str(c.start_date),
            "end_date": str(c.end_date) if c.end_date else "",
            "total_value": float(c.total_value),
            "pct_complete": round(pct_complete, 1),
            "rag": rag,
            "uninvoiced": round(uninvoiced, 2) if uninvoiced_alert else 0,
            "uninvoiced_alert": uninvoiced_alert,
        })
    return JsonResponse({"contracts": cards})


def _compute_rag(contract, pct_complete, has_overrun, today):
    """Compute RAG status: green/yellow/red."""
    if has_overrun:
        return "red"

    if contract.end_date:
        total_days = (contract.end_date - contract.start_date).days or 1
        elapsed_days = (today - contract.start_date).days
        expected_pct = (elapsed_days / total_days) * 100

        diff = expected_pct - pct_complete
        if diff > 10:
            return "red"
        elif diff > 0:
            return "yellow"

    return "green"


# ---------------------------------------------------------------------------
# Phase 4: Alerts API
# ---------------------------------------------------------------------------

@require_GET
def api_alerts(request):
    """Scan active contracts and return alert items."""
    today = timezone.now().date()
    alerts = []

    active_contracts = Contract.objects.filter(status="active")
    for c in active_contracts:
        # 1. WOs with no timesheet entry in last 3 business days
        three_bdays_ago = _subtract_business_days(today, 3)
        stalled_wos = c.work_orders.filter(
            status__in=["open", "in_progress"],
        ).exclude(
            timesheets__date__gte=three_bdays_ago,
        )
        for wo in stalled_wos:
            alerts.append({
                "type": "stalled_work",
                "severity": "warning",
                "contract": c.name,
                "contract_id": c.pk,
                "message": f"WO-{wo.wo_number} has no timesheet entry in last 3 business days",
            })

        # 2. ContractItems approaching 90% of budget
        for item in c.items.all():
            completed = item.wo_details.filter(approved=True).aggregate(
                total=Coalesce(Sum("qty"), Decimal("0"))
            )["total"]
            if item.budgeted_qty and completed >= item.budgeted_qty * Decimal("0.9"):
                pct = float(completed / item.budgeted_qty * 100)
                alerts.append({
                    "type": "budget_approaching",
                    "severity": "danger" if pct >= 100 else "warning",
                    "contract": c.name,
                    "contract_id": c.pk,
                    "message": f"{item.description} at {pct:.0f}% of budgeted qty",
                })

        # 3. Locates expiring within 5 business days
        five_bdays = _add_business_days(today, 5)
        expiring_locates = c.locates.filter(
            status="active",
            expiry_date__gte=today,
            expiry_date__lte=five_bdays,
        )
        for loc in expiring_locates:
            alerts.append({
                "type": "locate_expiring",
                "severity": "warning",
                "contract": c.name,
                "contract_id": c.pk,
                "message": f"Locate {loc.ticket_number} expires {loc.expiry_date}",
            })

        # 4. Revenue leakage: approved WO qty but no invoice in 30+ days
        thirty_days_ago = today - timedelta(days=30)
        latest_invoice = c.invoices.order_by("-date").first()
        if latest_invoice is None or latest_invoice.date < thirty_days_ago:
            approved_wods = WODetail.objects.filter(
                work_order__contract=c, approved=True
            ).exists()
            if approved_wods:
                alerts.append({
                    "type": "revenue_leakage",
                    "severity": "danger",
                    "contract": c.name,
                    "contract_id": c.pk,
                    "message": f"Approved WO quantities exist but no invoice in 30+ days",
                })

        # 5. Contract end date within 30 days and % complete < 80%
        if c.end_date and (c.end_date - today).days <= 30:
            items = c.items.all()
            total_val = sum(float(i.budgeted_qty * i.unit_price) for i in items)
            completed_val = 0.0
            for item in items:
                comp = float(item.wo_details.filter(approved=True).aggregate(
                    total=Coalesce(Sum("qty"), Decimal("0"))
                )["total"])
                completed_val += comp * float(item.unit_price)
            pct = (completed_val / total_val * 100) if total_val else 0
            if pct < 80:
                alerts.append({
                    "type": "deadline_risk",
                    "severity": "danger",
                    "contract": c.name,
                    "contract_id": c.pk,
                    "message": f"End date within 30 days but only {pct:.0f}% complete",
                })

    return JsonResponse({"alerts": alerts})


def _subtract_business_days(start_date, days):
    current = start_date
    count = 0
    while count < days:
        current -= timedelta(days=1)
        if current.weekday() < 5:
            count += 1
    return current


def _add_business_days(start_date, days):
    current = start_date
    count = 0
    while count < days:
        current += timedelta(days=1)
        if current.weekday() < 5:
            count += 1
    return current
