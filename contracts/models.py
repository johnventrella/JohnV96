from django.db import models
from django.conf import settings
from django.utils import timezone


class Client(models.Model):
    name = models.CharField(max_length=200)
    contact_name = models.CharField(max_length=200, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)

    def __str__(self):
        return self.name


class Contract(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("complete", "Complete"),
        ("on_hold", "On Hold"),
        ("cancelled", "Cancelled"),
    ]
    name = models.CharField(max_length=300)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="contracts")
    contract_number = models.CharField(max_length=50, unique=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    total_value = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # TODO:JOHN - Is there an estimated labour cost field on contracts?
    # Using this for Phase 5 labour burn rate comparison.
    estimated_labour_cost = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.contract_number} - {self.name}"


class ContractItem(models.Model):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=500)
    unit = models.CharField(max_length=50, help_text="e.g. m3, m2, LM, EA, HR")
    budgeted_qty = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    item_number = models.CharField(max_length=50, blank=True)

    class Meta:
        ordering = ["item_number", "pk"]

    def __str__(self):
        return f"{self.item_number} {self.description}"

    @property
    def total_value(self):
        return self.budgeted_qty * self.unit_price


class WorkOrder(models.Model):
    STATUS_CHOICES = [
        ("open", "Open"),
        ("in_progress", "In Progress"),
        ("complete", "Complete"),
        ("on_hold", "On Hold"),
    ]
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="work_orders")
    wo_number = models.CharField(max_length=50)
    description = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    location = models.CharField(max_length=300, blank=True)
    scheduled_date = models.DateField(null=True, blank=True)
    completed_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"WO-{self.wo_number}"


class WODetail(models.Model):
    """Line items on a work order linking back to contract items with quantities."""
    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name="details")
    contract_item = models.ForeignKey(ContractItem, on_delete=models.CASCADE, related_name="wo_details")
    qty = models.DecimalField(max_digits=12, decimal_places=2)
    approved = models.BooleanField(default=False)
    date_performed = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    # Concrete-specific fields for warranty risk scoring (Phase 5)
    is_concrete = models.BooleanField(default=False)
    air_content = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    wcm_ratio = models.DecimalField(max_digits=5, decimal_places=3, null=True, blank=True,
                                    help_text="Water/cite material ratio")
    inspector_present = models.BooleanField(null=True, blank=True)
    cylinder_breaks_passing = models.BooleanField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"WOD {self.work_order} - {self.contract_item} x{self.qty}"


class Invoice(models.Model):
    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("submitted", "Submitted"),
        ("approved", "Approved"),
        ("paid", "Paid"),
    ]
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="invoices")
    invoice_number = models.CharField(max_length=50)
    date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    holdback_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="draft")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"INV-{self.invoice_number}"


class Locate(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("expired", "Expired"),
    ]
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="locates")
    work_order = models.ForeignKey(WorkOrder, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="locates")
    ticket_number = models.CharField(max_length=100)
    request_date = models.DateField()
    expiry_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-expiry_date"]

    def __str__(self):
        return f"Locate {self.ticket_number}"

    @property
    def is_expired(self):
        return self.expiry_date < timezone.now().date()

    @property
    def days_until_expiry(self):
        return (self.expiry_date - timezone.now().date()).days


class CrewMember(models.Model):
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=100, blank=True)
    # TODO:JOHN - Is there a per-role labour rate? Using flat rate from settings as fallback.
    hourly_rate = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    def get_rate(self):
        if self.hourly_rate:
            return self.hourly_rate
        return settings.LABOUR_RATE_DEFAULT


class Timesheet(models.Model):
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="timesheets")
    crew_member = models.ForeignKey(CrewMember, on_delete=models.CASCADE, related_name="timesheets")
    work_order = models.ForeignKey(WorkOrder, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="timesheets")
    date = models.DateField()
    hours = models.DecimalField(max_digits=5, decimal_places=2)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"{self.crew_member} - {self.date} - {self.hours}h"


class PreconDoc(models.Model):
    """Pre-construction document linked to a contract."""
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="precon_docs")
    title = models.CharField(max_length=300)
    doc_type = models.CharField(max_length=100, blank=True)
    created_date = models.DateField()
    file_path = models.CharField(max_length=500, blank=True)
    notes = models.TextField(blank=True)

    def __str__(self):
        return self.title


class DailyLog(models.Model):
    """Phase 3: Daily production log with weather and notes."""
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="daily_logs")
    date = models.DateField()
    weather = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ["contract", "date"]
        ordering = ["-date"]

    def __str__(self):
        return f"DailyLog {self.contract} - {self.date}"


class WarrantyRiskScore(models.Model):
    """Phase 5: Warranty risk score for completed concrete work orders."""
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="warranty_scores")
    work_order = models.ForeignKey(WorkOrder, on_delete=models.CASCADE, related_name="warranty_scores")
    score = models.IntegerField(default=0, help_text="0-100, higher = more risk")
    flags = models.JSONField(default=dict, blank=True)
    calculated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-score"]

    def __str__(self):
        return f"WRS {self.work_order} = {self.score}"


class SubPerformanceLog(models.Model):
    """Phase 5: Subcontractor performance tracking."""
    FLAG_CHOICES = [
        ("price_dispute", "Price Dispute"),
        ("unauthorized_qty", "Unauthorized Quantity"),
        ("change_order", "Change Order"),
        ("delay", "Delay"),
    ]
    sub_name = models.CharField(max_length=200)
    contract = models.ForeignKey(Contract, on_delete=models.CASCADE, related_name="sub_logs")
    date = models.DateField()
    flag_type = models.CharField(max_length=30, choices=FLAG_CHOICES)
    notes = models.TextField(blank=True)
    resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"{self.sub_name} - {self.flag_type} ({self.date})"
