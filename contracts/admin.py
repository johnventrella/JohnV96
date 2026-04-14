from django.contrib import admin
from .models import (
    Client, Contract, ContractItem, WorkOrder, WODetail,
    Invoice, Locate, CrewMember, Timesheet, PreconDoc,
    DailyLog, WarrantyRiskScore, SubPerformanceLog,
)


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ["name", "contact_name", "contact_email"]
    search_fields = ["name"]


class ContractItemInline(admin.TabularInline):
    model = ContractItem
    extra = 1


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = ["contract_number", "name", "client", "status", "start_date", "end_date", "total_value"]
    list_filter = ["status", "client"]
    search_fields = ["name", "contract_number"]
    inlines = [ContractItemInline]


@admin.register(ContractItem)
class ContractItemAdmin(admin.ModelAdmin):
    list_display = ["item_number", "description", "contract", "budgeted_qty", "unit", "unit_price"]
    list_filter = ["contract"]


class WODetailInline(admin.TabularInline):
    model = WODetail
    extra = 1


@admin.register(WorkOrder)
class WorkOrderAdmin(admin.ModelAdmin):
    list_display = ["wo_number", "contract", "status", "location", "scheduled_date"]
    list_filter = ["status", "contract"]
    search_fields = ["wo_number", "description"]
    inlines = [WODetailInline]


@admin.register(WODetail)
class WODetailAdmin(admin.ModelAdmin):
    list_display = ["work_order", "contract_item", "qty", "approved", "date_performed"]
    list_filter = ["approved", "is_concrete"]


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ["invoice_number", "contract", "date", "amount", "status"]
    list_filter = ["status", "contract"]


@admin.register(Locate)
class LocateAdmin(admin.ModelAdmin):
    list_display = ["ticket_number", "contract", "request_date", "expiry_date", "status"]
    list_filter = ["status", "contract"]


@admin.register(CrewMember)
class CrewMemberAdmin(admin.ModelAdmin):
    list_display = ["name", "role", "hourly_rate", "active"]
    list_filter = ["active"]


@admin.register(Timesheet)
class TimesheetAdmin(admin.ModelAdmin):
    list_display = ["crew_member", "contract", "date", "hours"]
    list_filter = ["contract", "date"]


@admin.register(PreconDoc)
class PreconDocAdmin(admin.ModelAdmin):
    list_display = ["title", "contract", "doc_type", "created_date"]


@admin.register(DailyLog)
class DailyLogAdmin(admin.ModelAdmin):
    list_display = ["contract", "date", "weather"]
    list_filter = ["contract"]


@admin.register(WarrantyRiskScore)
class WarrantyRiskScoreAdmin(admin.ModelAdmin):
    list_display = ["work_order", "contract", "score", "calculated_at"]
    list_filter = ["contract"]


@admin.register(SubPerformanceLog)
class SubPerformanceLogAdmin(admin.ModelAdmin):
    list_display = ["sub_name", "contract", "flag_type", "date", "resolved"]
    list_filter = ["flag_type", "resolved", "contract"]
