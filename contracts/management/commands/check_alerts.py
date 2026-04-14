"""
Phase 4: Alerts Engine management command.

Scans all active contracts and flags:
- WOs with no timesheet entry in last 3 business days (stalled work)
- ContractItems approaching 90% of budget quantity
- Locates expiring within 5 business days
- Invoices where approved WO quantities exist but no invoice in 30+ days
- Contracts where end date is within 30 days and % complete < 80%

Usage:
    python manage.py check_alerts
    python manage.py check_alerts --email admin@example.com
"""

from datetime import timedelta
from decimal import Decimal

from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from contracts.models import Contract, WODetail


class Command(BaseCommand):
    help = "Scan active contracts for alerts and optionally email a digest."

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            type=str,
            default="",
            help="Email address to send the alert digest to",
        )

    def handle(self, *args, **options):
        today = timezone.now().date()
        alerts = []
        active_contracts = Contract.objects.filter(status="active")

        for c in active_contracts:
            # 1. Stalled WOs
            three_bdays_ago = self._subtract_business_days(today, 3)
            stalled_wos = c.work_orders.filter(
                status__in=["open", "in_progress"],
            ).exclude(
                timesheets__date__gte=three_bdays_ago,
            )
            for wo in stalled_wos:
                alerts.append(
                    f"[STALLED] {c.name}: WO-{wo.wo_number} — "
                    f"no timesheet in last 3 business days"
                )

            # 2. Budget approaching 90%
            for item in c.items.all():
                completed = item.wo_details.filter(approved=True).aggregate(
                    total=Coalesce(Sum("qty"), Decimal("0"))
                )["total"]
                if item.budgeted_qty and completed >= item.budgeted_qty * Decimal("0.9"):
                    pct = float(completed / item.budgeted_qty * 100)
                    label = "OVERRUN" if pct >= 100 else "BUDGET"
                    alerts.append(
                        f"[{label}] {c.name}: {item.description} at {pct:.0f}% of budget"
                    )

            # 3. Locates expiring within 5 business days
            five_bdays = self._add_business_days(today, 5)
            expiring = c.locates.filter(
                status="active",
                expiry_date__gte=today,
                expiry_date__lte=five_bdays,
            )
            for loc in expiring:
                alerts.append(
                    f"[LOCATE] {c.name}: {loc.ticket_number} expires {loc.expiry_date}"
                )

            # 4. Revenue leakage
            thirty_days_ago = today - timedelta(days=30)
            latest_inv = c.invoices.order_by("-date").first()
            if latest_inv is None or latest_inv.date < thirty_days_ago:
                has_approved = WODetail.objects.filter(
                    work_order__contract=c, approved=True
                ).exists()
                if has_approved:
                    alerts.append(
                        f"[REVENUE] {c.name}: Approved WO quantities but no invoice in 30+ days"
                    )

            # 5. Deadline risk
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
                    alerts.append(
                        f"[DEADLINE] {c.name}: End date within 30 days, "
                        f"only {pct:.0f}% complete"
                    )

        # Output
        if not alerts:
            self.stdout.write(self.style.SUCCESS("No alerts found."))
            return

        self.stdout.write(self.style.WARNING(f"\n=== {len(alerts)} ALERT(S) ===\n"))
        for a in alerts:
            self.stdout.write(f"  {a}")
        self.stdout.write("")

        # Email digest
        email = options.get("email", "")
        if email:
            body = "JohnV96 Alert Digest\n\n" + "\n".join(alerts)
            try:
                send_mail(
                    subject=f"JohnV96 Alerts: {len(alerts)} items require attention",
                    message=body,
                    from_email="alerts@johnv96.local",
                    recipient_list=[email],
                    fail_silently=False,
                )
                self.stdout.write(self.style.SUCCESS(f"Digest emailed to {email}"))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"Failed to send email: {e}"))

    def _subtract_business_days(self, start_date, days):
        current = start_date
        count = 0
        while count < days:
            current -= timedelta(days=1)
            if current.weekday() < 5:
                count += 1
        return current

    def _add_business_days(self, start_date, days):
        current = start_date
        count = 0
        while count < days:
            current += timedelta(days=1)
            if current.weekday() < 5:
                count += 1
        return current
