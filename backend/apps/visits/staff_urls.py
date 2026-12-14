"""URL routes for the authorized staff dashboard."""

from django.urls import path

from .staff_views import (
    StaffDashboardSummaryView,
    StaffDashboardVisitsView,
    StaffVisitorHistoryView,
)

urlpatterns = [
    path("summary/", StaffDashboardSummaryView.as_view(), name="staff-dashboard-summary"),
    path("visits/", StaffDashboardVisitsView.as_view(), name="staff-dashboard-visits"),
    path(
        "visitors/<uuid:visitor_id>/history/",
        StaffVisitorHistoryView.as_view(),
        name="staff-visitor-history",
    ),
]
