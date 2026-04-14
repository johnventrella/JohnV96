import json
from datetime import timedelta, date
from decimal import Decimal

from django.conf import settings
from django.db.models import Sum, Q, Count, F, Value, CharField
from django.db.models.functions import Coalesce
from django.http import JsonResponse, HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST, require_GET

from .models import (
    Contract, ContractItem, WorkOrder, WODetail, Invoice,
    Locate, Timesheet, CrewMember, PreconDoc, DailyLog,
    WarrantyRiskScore, SubPerformanceLog,
)


# ---------------------------------------------------------------------------
# Phase 1: Contract Dashboard (shell page)
# ---------------------------------------------------------------------------

def contract_dashboard(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    return render(request, "contracts/contract_dashboard.html", {"contract": contract})


# ---------------------------------------------------------------------------
# Phase 1 Panel 1: Quantity Progress
# ---------------------------------------------------------------------------

@require_GET
def api_quantity_progress(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    items = contract.items.all()
    rows = []
    for item in items:
        invoiced_qty = item.wo_details.filter(approved=True).aggregate(
            total=Coalesce(Sum("qty"), Decimal("0"))
        )["total"]
        pct = (invoiced_qty / item.budgeted_qty * 100) if item.budgeted_qty else 0
        remaining = item.budgeted_qty - invoiced_qty
        rows.append({
            "item_number": item.item_number,
            "description": item.description,
            "unit": item.unit,
            "budgeted_qty": float(item.budgeted_qty),
            "invoiced_qty": float(invoiced_qty),
            "pct_complete": round(float(pct), 1),
            "remaining_qty": float(remaining),
            "overrun": pct > 100,
        })
    return JsonResponse({"rows": rows})


# ---------------------------------------------------------------------------
# Phase 1 Panel 2: Financial Summary
# ---------------------------------------------------------------------------

@require_GET
def api_financial_summary(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    total_value = float(contract.total_value)
    total_invoiced = float(
        contract.invoices.aggregate(total=Coalesce(Sum("amount"), Decimal("0")))["total"]
    )
    holdback_outstanding = float(
        contract.invoices.aggregate(total=Coalesce(Sum("holdback_amount"), Decimal("0")))["total"]
    )

    # Estimated cost: timesheet hours * labour rate
    timesheets = contract.timesheets.select_related("crew_member").all()
    estimated_cost = sum(
        float(ts.hours) * float(ts.crew_member.get_rate()) for ts in timesheets
    )

    gross_margin = total_invoiced - estimated_cost if total_invoiced else 0

    return JsonResponse({
        "total_value": total_value,
        "total_invoiced": total_invoiced,
        "estimated_cost": round(estimated_cost, 2),
        "gross_margin": round(gross_margin, 2),
        "holdback_outstanding": holdback_outstanding,
    })


# ---------------------------------------------------------------------------
# Phase 1 Panel 3: Work Order Status Strip
# ---------------------------------------------------------------------------

@require_GET
def api_wo_status(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    counts = {}
    for status_val, status_label in WorkOrder.STATUS_CHOICES:
        counts[status_val] = contract.work_orders.filter(status=status_val).count()
    return JsonResponse({"counts": counts})


@require_GET
def api_wo_list(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    status = request.GET.get("status", "")
    qs = contract.work_orders.all()
    if status:
        qs = qs.filter(status=status)
    wos = []
    for wo in qs[:50]:
        wos.append({
            "id": wo.pk,
            "wo_number": wo.wo_number,
            "description": wo.description,
            "status": wo.status,
            "location": wo.location,
            "scheduled_date": str(wo.scheduled_date) if wo.scheduled_date else "",
        })
    return JsonResponse({"work_orders": wos})


# ---------------------------------------------------------------------------
# Phase 1 Panel 4: Locate Status Widget
# ---------------------------------------------------------------------------

@require_GET
def api_locate_status(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    today = timezone.now().date()
    five_days = today + timedelta(days=5)

    locates = contract.locates.all()
    active_count = locates.filter(expiry_date__gte=today, status="active").count()
    expired_count = locates.filter(Q(expiry_date__lt=today) | Q(status="expired")).count()
    expiring_count = locates.filter(
        expiry_date__gte=today, expiry_date__lte=five_days, status="active"
    ).count()

    # Check if expired locates have linked open WOs
    expired_with_open_wo = locates.filter(
        Q(expiry_date__lt=today) | Q(status="expired"),
        work_order__isnull=False,
        work_order__status__in=["open", "in_progress"],
    ).exists()

    return JsonResponse({
        "active": active_count,
        "expired": expired_count,
        "expiring_soon": expiring_count,
        "expired_with_open_wo": expired_with_open_wo,
    })


# ---------------------------------------------------------------------------
# Phase 1 Panel 5: Crew Utilization (this week)
# ---------------------------------------------------------------------------

@require_GET
def api_crew_utilization(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    today = timezone.now().date()
    start_of_week = today - timedelta(days=today.weekday())  # Monday
    end_of_week = start_of_week + timedelta(days=6)

    crew_hours = (
        contract.timesheets
        .filter(date__gte=start_of_week, date__lte=end_of_week)
        .values("crew_member__name")
        .annotate(total_hours=Sum("hours"))
        .order_by("-total_hours")
    )
    rows = [
        {"name": ch["crew_member__name"], "hours": float(ch["total_hours"])}
        for ch in crew_hours
    ]
    max_hours = max((r["hours"] for r in rows), default=0)
    return JsonResponse({"rows": rows, "max_hours": max_hours})


# ---------------------------------------------------------------------------
# Phase 3: Daily Production Report
# ---------------------------------------------------------------------------

def daily_report(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    report_date_str = request.GET.get("date", "")
    if report_date_str:
        try:
            report_date = date.fromisoformat(report_date_str)
        except ValueError:
            report_date = timezone.now().date()
    else:
        report_date = timezone.now().date()

    # Work performed that day
    wo_details = (
        WODetail.objects.filter(
            work_order__contract=contract,
            date_performed=report_date,
        )
        .select_related("contract_item", "work_order")
        .order_by("contract_item__description")
    )

    # Group by contract item
    work_groups = {}
    for wod in wo_details:
        desc = wod.contract_item.description
        if desc not in work_groups:
            work_groups[desc] = {"items": [], "total_qty": Decimal("0"), "unit": wod.contract_item.unit}
        work_groups[desc]["items"].append(wod)
        work_groups[desc]["total_qty"] += wod.qty

    # Crew on site
    crew_timesheets = (
        Timesheet.objects.filter(contract=contract, date=report_date)
        .select_related("crew_member")
        .order_by("crew_member__name")
    )

    # Active locates
    locates = contract.locates.filter(
        request_date__lte=report_date,
        expiry_date__gte=report_date,
        status="active",
    )

    # Precon docs created that day
    precon_docs = contract.precon_docs.filter(created_date=report_date)

    # Daily log
    daily_log, _ = DailyLog.objects.get_or_create(contract=contract, date=report_date)

    context = {
        "contract": contract,
        "report_date": report_date,
        "work_groups": work_groups,
        "crew_timesheets": crew_timesheets,
        "locates": locates,
        "precon_docs": precon_docs,
        "daily_log": daily_log,
    }
    return render(request, "contracts/daily_report.html", context)


@require_POST
def save_daily_log(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    report_date_str = request.POST.get("date", "")
    try:
        report_date = date.fromisoformat(report_date_str)
    except ValueError:
        report_date = timezone.now().date()

    log, _ = DailyLog.objects.get_or_create(contract=contract, date=report_date)
    log.weather = request.POST.get("weather", "")
    log.notes = request.POST.get("notes", "")
    log.save()
    return redirect(f"/contracts/{contract_id}/daily-report/?date={report_date}")


def daily_report_pdf(request, contract_id):
    """Export daily report as PDF. Uses ReportLab if available, else plain HTML."""
    contract = get_object_or_404(Contract, pk=contract_id)
    report_date_str = request.GET.get("date", "")
    try:
        report_date = date.fromisoformat(report_date_str)
    except ValueError:
        report_date = timezone.now().date()

    text = _build_daily_report_text(contract, report_date)

    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        import io

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=letter)
        styles = getSampleStyleSheet()
        story = []
        for line in text.split("\n"):
            if line.startswith("==="):
                continue
            if line.startswith("---"):
                story.append(Spacer(1, 12))
                continue
            style = styles["Heading2"] if line.startswith("#") else styles["Normal"]
            clean = line.lstrip("# ")
            story.append(Paragraph(clean, style))
            story.append(Spacer(1, 4))
        doc.build(story)
        buf.seek(0)
        response = HttpResponse(buf.read(), content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="daily_report_{contract_id}_{report_date}.pdf"'
        )
        return response
    except ImportError:
        # Fallback: render as downloadable HTML
        response = HttpResponse(content_type="text/html")
        response["Content-Disposition"] = (
            f'attachment; filename="daily_report_{contract_id}_{report_date}.html"'
        )
        html = f"<html><head><title>Daily Report</title></head><body><pre>{text}</pre></body></html>"
        response.write(html)
        return response


@require_GET
def daily_report_text(request, contract_id):
    """Plain text version of the daily report for copy/paste to email."""
    contract = get_object_or_404(Contract, pk=contract_id)
    report_date_str = request.GET.get("date", "")
    try:
        report_date = date.fromisoformat(report_date_str)
    except ValueError:
        report_date = timezone.now().date()
    text = _build_daily_report_text(contract, report_date)
    return HttpResponse(text, content_type="text/plain")


def _build_daily_report_text(contract, report_date):
    """Build plain-text daily production report."""
    lines = []
    lines.append(f"DAILY PRODUCTION REPORT")
    lines.append(f"Contract: {contract.name} ({contract.contract_number})")
    lines.append(f"Date: {report_date}")
    lines.append("=" * 60)

    # Daily log
    try:
        log = DailyLog.objects.get(contract=contract, date=report_date)
        if log.weather:
            lines.append(f"\nWeather: {log.weather}")
        if log.notes:
            lines.append(f"Notes: {log.notes}")
    except DailyLog.DoesNotExist:
        pass

    # Work performed
    lines.append("\n--- WORK PERFORMED ---")
    wo_details = (
        WODetail.objects.filter(work_order__contract=contract, date_performed=report_date)
        .select_related("contract_item", "work_order")
        .order_by("contract_item__description")
    )
    if wo_details:
        current_desc = None
        for wod in wo_details:
            desc = wod.contract_item.description
            if desc != current_desc:
                lines.append(f"\n  {desc}:")
                current_desc = desc
            lines.append(f"    WO-{wod.work_order.wo_number}: {wod.qty} {wod.contract_item.unit}")
    else:
        lines.append("  No work recorded.")

    # Crew on site
    lines.append("\n--- CREW ON SITE ---")
    crew_ts = (
        Timesheet.objects.filter(contract=contract, date=report_date)
        .select_related("crew_member")
        .order_by("crew_member__name")
    )
    if crew_ts:
        for ts in crew_ts:
            lines.append(f"  {ts.crew_member.name}: {ts.hours}h")
    else:
        lines.append("  No timesheets recorded.")

    # Locates
    lines.append("\n--- ACTIVE LOCATES ---")
    locates = contract.locates.filter(
        request_date__lte=report_date, expiry_date__gte=report_date, status="active"
    )
    if locates:
        for loc in locates:
            lines.append(f"  {loc.ticket_number} (expires {loc.expiry_date})")
    else:
        lines.append("  None.")

    # Precon docs
    lines.append("\n--- PRECON DOCS CREATED ---")
    docs = contract.precon_docs.filter(created_date=report_date)
    if docs:
        for doc in docs:
            lines.append(f"  {doc.title}")
    else:
        lines.append("  None.")

    lines.append("\n" + "=" * 60)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Phase 5: Warranty Risk
# ---------------------------------------------------------------------------

@require_GET
def api_warranty_risk(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    _recalculate_warranty_scores(contract)
    scores = contract.warranty_scores.select_related("work_order").all()
    rows = []
    for ws in scores:
        rows.append({
            "work_order": ws.work_order.wo_number,
            "work_order_id": ws.work_order.pk,
            "score": ws.score,
            "flags": ws.flags,
        })
    return JsonResponse({"rows": rows})


def _recalculate_warranty_scores(contract):
    """Recalculate warranty risk scores for all completed concrete WOs."""
    concrete_wos = contract.work_orders.filter(
        status="complete",
        details__is_concrete=True,
    ).distinct()

    for wo in concrete_wos:
        score = 0
        flags = {}
        concrete_details = wo.details.filter(is_concrete=True)

        # Season poured: winter = +30
        pour_dates = concrete_details.exclude(date_performed__isnull=True).values_list(
            "date_performed", flat=True
        )
        winter_months = {11, 12, 1, 2, 3}
        if any(d.month in winter_months for d in pour_dates):
            score += 30
            flags["winter_pour"] = "Concrete poured in winter months"

        # Air content in range: typical 4-7%. Out of range = +20
        air_vals = concrete_details.exclude(air_content__isnull=True).values_list(
            "air_content", flat=True
        )
        if air_vals:
            avg_air = sum(air_vals) / len(air_vals)
            if avg_air < 4 or avg_air > 7:
                score += 20
                flags["air_content_out_of_range"] = f"Avg air content {avg_air:.1f}% (target 4-7%)"
            else:
                score -= 20
                flags["air_content_ok"] = f"Avg air content {avg_air:.1f}% within range"

        # W/CM ratio: target < 0.45. Above = +15
        wcm_vals = concrete_details.exclude(wcm_ratio__isnull=True).values_list(
            "wcm_ratio", flat=True
        )
        if wcm_vals:
            avg_wcm = sum(wcm_vals) / len(wcm_vals)
            if avg_wcm > Decimal("0.45"):
                score += 15
                flags["wcm_high"] = f"Avg w/cm ratio {avg_wcm:.3f} (target <0.45)"
            else:
                score -= 15
                flags["wcm_ok"] = f"Avg w/cm ratio {avg_wcm:.3f} within range"

        # Inspector present: no = +10
        inspector_present = concrete_details.filter(inspector_present=True).exists()
        if not inspector_present:
            score += 10
            flags["no_inspector"] = "No inspector present during pour"
        else:
            score -= 10
            flags["inspector_present"] = "Inspector was present"

        # Cylinder breaks passing: no = +25
        breaks_passing = concrete_details.filter(cylinder_breaks_passing=True).exists()
        if not breaks_passing:
            score += 25
            flags["cylinder_breaks_failing"] = "Cylinder breaks not passing"
        else:
            score -= 25
            flags["cylinder_breaks_ok"] = "Cylinder breaks passing"

        # Clamp score to 0-100
        score = max(0, min(100, score))

        WarrantyRiskScore.objects.update_or_create(
            contract=contract, work_order=wo,
            defaults={"score": score, "flags": flags},
        )


def warranty_risk_pdf(request, contract_id):
    """Export warranty risk scores as PDF."""
    contract = get_object_or_404(Contract, pk=contract_id)
    _recalculate_warranty_scores(contract)
    scores = contract.warranty_scores.select_related("work_order").all()

    lines = [
        f"WARRANTY RISK REPORT",
        f"Contract: {contract.name} ({contract.contract_number})",
        f"Date: {timezone.now().date()}",
        "=" * 60,
    ]
    for ws in scores:
        lines.append(f"\nWO-{ws.work_order.wo_number} — Score: {ws.score}/100")
        for key, val in ws.flags.items():
            lines.append(f"  - {val}")
    lines.append("\n" + "=" * 60)
    text = "\n".join(lines)

    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        import io

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=letter)
        styles = getSampleStyleSheet()
        story = []
        for line in text.split("\n"):
            if line.startswith("==="):
                continue
            style = styles["Heading2"] if line.startswith("WARRANTY") else styles["Normal"]
            story.append(Paragraph(line.replace("<", "&lt;"), style))
            story.append(Spacer(1, 4))
        doc.build(story)
        buf.seek(0)
        resp = HttpResponse(buf.read(), content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="warranty_risk_{contract_id}.pdf"'
        )
        return resp
    except ImportError:
        resp = HttpResponse(content_type="text/html")
        resp["Content-Disposition"] = (
            f'attachment; filename="warranty_risk_{contract_id}.html"'
        )
        resp.write(f"<html><body><pre>{text}</pre></body></html>")
        return resp


# ---------------------------------------------------------------------------
# Phase 5: Contract Completion Forecast
# ---------------------------------------------------------------------------

@require_GET
def api_forecast(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    today = timezone.now().date()
    fourteen_days_ago = today - timedelta(days=14)

    items = contract.items.all()
    total_budgeted_value = sum(float(i.budgeted_qty * i.unit_price) for i in items)

    if total_budgeted_value == 0:
        return JsonResponse({"forecast": None, "reason": "No contract items"})

    # Qty completed per item in last 14 days (approved WO details)
    recent_qty_value = Decimal("0")
    total_completed_value = Decimal("0")
    for item in items:
        recent = item.wo_details.filter(
            approved=True, date_performed__gte=fourteen_days_ago
        ).aggregate(total=Coalesce(Sum("qty"), Decimal("0")))["total"]
        recent_qty_value += recent * item.unit_price

        all_completed = item.wo_details.filter(approved=True).aggregate(
            total=Coalesce(Sum("qty"), Decimal("0"))
        )["total"]
        total_completed_value += all_completed * item.unit_price

    pct_complete = float(total_completed_value) / total_budgeted_value * 100 if total_budgeted_value else 0
    remaining_value = float(Decimal(str(total_budgeted_value)) - total_completed_value)

    if recent_qty_value > 0:
        daily_rate = float(recent_qty_value) / 14
        days_remaining = remaining_value / daily_rate if daily_rate > 0 else None
    else:
        daily_rate = 0
        days_remaining = None

    forecast_date = None
    variance_days = None
    if days_remaining is not None:
        forecast_date = str(today + timedelta(days=int(days_remaining)))
        if contract.end_date:
            variance_days = (contract.end_date - date.fromisoformat(forecast_date)).days

    return JsonResponse({
        "pct_complete": round(pct_complete, 1),
        "daily_rate_value": round(daily_rate, 2),
        "forecast_date": forecast_date,
        "contracted_end_date": str(contract.end_date) if contract.end_date else None,
        "variance_days": variance_days,
    })


# ---------------------------------------------------------------------------
# Phase 5: Labour Cost Burn Rate
# ---------------------------------------------------------------------------

@require_GET
def api_labour_burn(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)

    timesheets = contract.timesheets.select_related("crew_member").all()
    total_hours = Decimal("0")
    total_cost = Decimal("0")
    for ts in timesheets:
        total_hours += ts.hours
        total_cost += ts.hours * Decimal(str(ts.crew_member.get_rate()))

    # Compute % complete
    items = contract.items.all()
    total_budgeted_value = sum(i.budgeted_qty * i.unit_price for i in items) or Decimal("1")
    total_completed_value = Decimal("0")
    for item in items:
        completed = item.wo_details.filter(approved=True).aggregate(
            total=Coalesce(Sum("qty"), Decimal("0"))
        )["total"]
        total_completed_value += completed * item.unit_price

    pct_complete = float(total_completed_value) / float(total_budgeted_value) * 100
    # Project total at completion
    if pct_complete > 0:
        projected_total = float(total_cost) / (pct_complete / 100)
    else:
        projected_total = None

    estimated_labour = float(contract.estimated_labour_cost) if contract.estimated_labour_cost else None

    return JsonResponse({
        "total_hours": float(total_hours),
        "total_cost_to_date": float(total_cost),
        "pct_complete": round(pct_complete, 1),
        "projected_total_at_completion": round(projected_total, 2) if projected_total else None,
        "estimated_labour_cost": estimated_labour,
    })


# ---------------------------------------------------------------------------
# Phase 5: Subcontractor Performance
# ---------------------------------------------------------------------------

@require_GET
def api_sub_performance(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    logs = contract.sub_logs.all().order_by("-date")[:50]
    rows = []
    for log in logs:
        rows.append({
            "id": log.pk,
            "sub_name": log.sub_name,
            "date": str(log.date),
            "flag_type": log.flag_type,
            "flag_display": log.get_flag_type_display(),
            "notes": log.notes,
            "resolved": log.resolved,
        })
    return JsonResponse({"rows": rows})


@require_POST
def sub_performance_create(request, contract_id):
    contract = get_object_or_404(Contract, pk=contract_id)
    SubPerformanceLog.objects.create(
        contract=contract,
        sub_name=request.POST.get("sub_name", ""),
        date=request.POST.get("date", timezone.now().date()),
        flag_type=request.POST.get("flag_type", "delay"),
        notes=request.POST.get("notes", ""),
        resolved=request.POST.get("resolved") == "on",
    )
    return redirect(f"/contracts/{contract_id}/dashboard/")


@require_POST
def sub_performance_edit(request, pk):
    log = get_object_or_404(SubPerformanceLog, pk=pk)
    log.sub_name = request.POST.get("sub_name", log.sub_name)
    log.date = request.POST.get("date", log.date)
    log.flag_type = request.POST.get("flag_type", log.flag_type)
    log.notes = request.POST.get("notes", log.notes)
    log.resolved = request.POST.get("resolved") == "on"
    log.save()
    return redirect(f"/contracts/{log.contract_id}/dashboard/")


@require_POST
def sub_performance_delete(request, pk):
    log = get_object_or_404(SubPerformanceLog, pk=pk)
    contract_id = log.contract_id
    log.delete()
    return redirect(f"/contracts/{contract_id}/dashboard/")


def sub_performance_summary(request):
    """Cross-contract subcontractor performance summary."""
    from django.db.models import Count
    summary = (
        SubPerformanceLog.objects
        .values("sub_name")
        .annotate(
            total=Count("id"),
            unresolved=Count("id", filter=Q(resolved=False)),
            contracts_count=Count("contract", distinct=True),
        )
        .order_by("-total")
    )
    return render(request, "contracts/sub_performance_summary.html", {"summary": summary})
