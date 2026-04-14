from django.urls import path
from . import views

app_name = "dashboard"

urlpatterns = [
    # Phase 2: Multi-contract operations dashboard
    path("", views.operations_dashboard, name="operations_dashboard"),
    path("api/contracts/", views.api_dashboard_contracts, name="api_dashboard_contracts"),

    # Phase 4: Alerts
    path("api/alerts/", views.api_alerts, name="api_alerts"),
]
