from django.urls import path
from . import views

app_name = "contracts"

urlpatterns = [
    # Phase 1: Contract Dashboard
    path("<int:contract_id>/dashboard/", views.contract_dashboard, name="contract_dashboard"),

    # Phase 1: Ajax panel endpoints
    path("<int:contract_id>/dashboard/api/quantity-progress/", views.api_quantity_progress, name="api_quantity_progress"),
    path("<int:contract_id>/dashboard/api/financial-summary/", views.api_financial_summary, name="api_financial_summary"),
    path("<int:contract_id>/dashboard/api/wo-status/", views.api_wo_status, name="api_wo_status"),
    path("<int:contract_id>/dashboard/api/wo-list/", views.api_wo_list, name="api_wo_list"),
    path("<int:contract_id>/dashboard/api/locate-status/", views.api_locate_status, name="api_locate_status"),
    path("<int:contract_id>/dashboard/api/crew-utilization/", views.api_crew_utilization, name="api_crew_utilization"),

    # Phase 3: Daily Production Report
    path("<int:contract_id>/daily-report/", views.daily_report, name="daily_report"),
    path("<int:contract_id>/daily-report/pdf/", views.daily_report_pdf, name="daily_report_pdf"),
    path("<int:contract_id>/daily-report/text/", views.daily_report_text, name="daily_report_text"),
    path("<int:contract_id>/daily-report/save-log/", views.save_daily_log, name="save_daily_log"),

    # Phase 5: Warranty Risk
    path("<int:contract_id>/dashboard/api/warranty-risk/", views.api_warranty_risk, name="api_warranty_risk"),
    path("<int:contract_id>/dashboard/api/warranty-risk/pdf/", views.warranty_risk_pdf, name="warranty_risk_pdf"),

    # Phase 5: Contract Completion Forecast
    path("<int:contract_id>/dashboard/api/forecast/", views.api_forecast, name="api_forecast"),

    # Phase 5: Labour Burn Rate
    path("<int:contract_id>/dashboard/api/labour-burn/", views.api_labour_burn, name="api_labour_burn"),

    # Phase 5: Sub Performance
    path("<int:contract_id>/dashboard/api/sub-performance/", views.api_sub_performance, name="api_sub_performance"),
    path("<int:contract_id>/sub-performance/create/", views.sub_performance_create, name="sub_performance_create"),
    path("sub-performance/<int:pk>/edit/", views.sub_performance_edit, name="sub_performance_edit"),
    path("sub-performance/<int:pk>/delete/", views.sub_performance_delete, name="sub_performance_delete"),

    # Phase 5: Sub Performance Summary (cross-contract)
    path("sub-performance-summary/", views.sub_performance_summary, name="sub_performance_summary"),
]
