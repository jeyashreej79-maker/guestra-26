"""URL routes for visit listing, inspection, approvals, and check-in/out."""

from django.urls import path

from .views import (
    VisitApproveView,
    VisitCheckInView,
    VisitCheckOutView,
    VisitDetailView,
    VisitListView,
    VisitRejectView,
)

urlpatterns = [
    path("", VisitListView.as_view(), name="visit-list"),
    path("<uuid:visit_id>/", VisitDetailView.as_view(), name="visit-detail"),
    path("<uuid:visit_id>/approve/", VisitApproveView.as_view(), name="visit-approve"),
    path("<uuid:visit_id>/reject/", VisitRejectView.as_view(), name="visit-reject"),
    path("<uuid:visit_id>/check-in/", VisitCheckInView.as_view(), name="visit-checkin"),
    path("<uuid:visit_id>/check-out/", VisitCheckOutView.as_view(), name="visit-checkout"),
]
