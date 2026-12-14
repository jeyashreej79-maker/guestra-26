"""Authorized staff dashboard API views with server-side filtering, pagination, and role-based field visibility."""

from math import ceil

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import Capability, user_has_permission
from apps.auditlogs.models import AuditLog
from apps.auditlogs.serializers import AuditLogSerializer
from apps.consents.models import Consent
from apps.visitors.models import Visitor
from apps.visits.models import Visit
from apps.visits.services import SECURITY_VISIBLE_VISIT_STATUSES


def _can_view_contact_pii(user: User) -> bool:
    return user.role == User.Role.ADMIN


def _can_view_audit_activity(user: User) -> bool:
    return user_has_permission(user, Capability.VIEW_AUDIT_LOGS)


def _serialize_dashboard_visit_row(visit: Visit, user: User) -> dict:
    visitor = visit.visitor
    active_consent = (
        visitor.consents.filter(withdrawn_at__isnull=True)
        .order_by("-consent_timestamp")
        .first()
    )
    show_pii = _can_view_contact_pii(user)

    return {
        "id": str(visit.id),
        "visitor_id": str(visitor.id),
        "full_name": visitor.full_name,
        "email": visitor.email if show_pii else None,
        "phone": visitor.phone if show_pii else None,
        "organization": visitor.organization,
        "host_name": visitor.host_name,
        "profile_source": visitor.profile_source,
        "field_sources": visitor.field_sources or {},
        "consent_status": {
            "data_processing_consent": bool(visitor.data_processing_consent),
            "voice_processing_consent": bool(
                active_consent.voice_processing_consent if active_consent else False
            ),
            "photo_consent": bool(visitor.photo_consent),
            "consent_text_version": (
                active_consent.consent_text_version if active_consent else ""
            ),
        },
        "purpose": visit.purpose,
        "purpose_category": visit.purpose_category,
        "status": visit.status,
        "scheduled_date": visit.scheduled_date.isoformat() if visit.scheduled_date else None,
        "check_in_time": visit.check_in_time.isoformat() if visit.check_in_time else None,
        "check_out_time": visit.check_out_time.isoformat() if visit.check_out_time else None,
        "created_at": visit.created_at.isoformat(),
        "visit_history_count": getattr(visit, "visitor_visit_count", None)
        or visitor.visits.count(),
    }


class StaffDashboardSummaryView(APIView):
    """Return role-scoped KPI summary, purpose breakdown, and authorized recent audit activity."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not user.is_active or user.role not in User.Role.values:
            return Response(status=status.HTTP_403_FORBIDDEN)

        qs = Visit.objects.all()
        is_security = user.role == User.Role.SECURITY_STAFF
        if is_security:
            qs = qs.filter(status__in=SECURITY_VISIBLE_VISIT_STATUSES)

        today = timezone.localdate()
        total_visitors_today = (
            qs.filter(Q(scheduled_date=today) | Q(created_at__date=today))
            .values("visitor_id")
            .distinct()
            .count()
        )

        status_counts = {
            row["status"]: row["count"]
            for row in qs.values("status").annotate(count=Count("id"))
        }

        purpose_summary = [
            {"purpose_category": row["purpose_category"], "count": row["count"]}
            for row in qs.values("purpose_category")
            .annotate(count=Count("id"))
            .order_by("-count", "purpose_category")
        ]

        can_audit = _can_view_audit_activity(user)
        recent_activity = []
        if can_audit:
            logs_qs = AuditLog.objects.select_related("user").all()[:15]
            recent_activity = AuditLogSerializer(logs_qs, many=True).data

        return Response(
            {
                "role": user.role,
                "permissions": {
                    "can_view_audit_activity": can_audit,
                    "can_view_pending": not is_security,
                    "can_view_rejected": not is_security,
                    "can_view_contact_pii": _can_view_contact_pii(user),
                },
                "total_visitors_today": total_visitors_today,
                "pending_approvals": None
                if is_security
                else status_counts.get(Visit.Status.PENDING, 0),
                "currently_inside": status_counts.get(Visit.Status.CHECKED_IN, 0),
                "completed_visits": status_counts.get(Visit.Status.CHECKED_OUT, 0),
                "rejected_visits": None
                if is_security
                else status_counts.get(Visit.Status.REJECTED, 0),
                "purpose_summary": purpose_summary,
                "recent_activity": recent_activity,
            },
            status=status.HTTP_200_OK,
        )


class StaffDashboardVisitsView(APIView):
    """Server-side filtered and paginated visitor/visit directory for authorized staff."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not user.is_active or user.role not in User.Role.values:
            return Response(status=status.HTTP_403_FORBIDDEN)

        qs = (
            Visit.objects.select_related("visitor")
            .prefetch_related("visitor__consents")
            .all()
        )

        if user.role == User.Role.SECURITY_STAFF:
            qs = qs.filter(status__in=SECURITY_VISIBLE_VISIT_STATUSES)

        params = request.query_params
        full_name = (params.get("full_name") or "").strip()
        if full_name:
            qs = qs.filter(visitor__full_name__icontains=full_name)

        # Restrict probing hidden PII filters when user role cannot view contact PII.
        if _can_view_contact_pii(user):
            phone = (params.get("phone") or "").strip()
            if phone:
                qs = qs.filter(visitor__phone__icontains=phone)
            email = (params.get("email") or "").strip()
            if email:
                qs = qs.filter(visitor__email__icontains=email)

        organization = (params.get("organization") or "").strip()
        if organization:
            qs = qs.filter(visitor__organization__icontains=organization)

        host = (params.get("host") or "").strip()
        if host:
            qs = qs.filter(visitor__host_name__icontains=host)

        visit_date = (params.get("visit_date") or "").strip()
        if visit_date:
            qs = qs.filter(
                Q(scheduled_date=visit_date) | Q(created_at__date=visit_date)
            )

        visit_status = (params.get("status") or "").strip().upper()
        if visit_status:
            if visit_status not in Visit.Status.values:
                return Response(
                    {"detail": f"Invalid visit status '{visit_status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(status=visit_status)

        purpose_category = (params.get("purpose_category") or "").strip().upper()
        if purpose_category:
            if purpose_category not in Visit.PurposeCategory.values:
                return Response(
                    {"detail": f"Invalid purpose category '{purpose_category}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(purpose_category=purpose_category)

        try:
            page = max(1, int(params.get("page", "1")))
        except ValueError:
            page = 1

        try:
            page_size = min(50, max(1, int(params.get("page_size", "10"))))
        except ValueError:
            page_size = 10

        total_count = qs.count()
        total_pages = max(1, ceil(total_count / page_size))
        if page > total_pages:
            page = total_pages

        offset = (page - 1) * page_size
        page_rows = list(qs[offset : offset + page_size])

        return Response(
            {
                "count": total_count,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_previous": page > 1,
                "results": [
                    _serialize_dashboard_visit_row(visit, user) for visit in page_rows
                ],
            },
            status=status.HTTP_200_OK,
        )


class StaffVisitorHistoryView(APIView):
    """Retrieve role-scoped visitor profile, consent status, and visit history."""

    permission_classes = [IsAuthenticated]

    def get(self, request, visitor_id):
        user = request.user
        if not user.is_active or user.role not in User.Role.values:
            return Response(status=status.HTTP_403_FORBIDDEN)

        visitor = Visitor.objects.filter(id=visitor_id).first()
        if not visitor:
            return Response({"detail": "Visitor not found."}, status=status.HTTP_404_NOT_FOUND)

        visits_qs = visitor.visits.order_by("-created_at")
        if user.role == User.Role.SECURITY_STAFF:
            visits_qs = visits_qs.filter(status__in=SECURITY_VISIBLE_VISIT_STATUSES)
            if not visits_qs.exists():
                return Response(
                    {"detail": "Security staff can only view approved or active visitors."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        active_consent = (
            Consent.objects.filter(visitor=visitor, withdrawn_at__isnull=True)
            .order_by("-consent_timestamp")
            .first()
        )
        show_pii = _can_view_contact_pii(user)

        return Response(
            {
                "visitor": {
                    "id": str(visitor.id),
                    "full_name": visitor.full_name,
                    "email": visitor.email if show_pii else None,
                    "phone": visitor.phone if show_pii else None,
                    "organization": visitor.organization,
                    "host_name": visitor.host_name,
                    "profile_source": visitor.profile_source,
                    "field_sources": visitor.field_sources or {},
                    "status": visitor.status,
                },
                "consent_status": {
                    "data_processing_consent": bool(visitor.data_processing_consent),
                    "voice_processing_consent": bool(
                        active_consent.voice_processing_consent if active_consent else False
                    ),
                    "photo_consent": bool(visitor.photo_consent),
                    "consent_text_version": (
                        active_consent.consent_text_version if active_consent else ""
                    ),
                },
                "visit_history": [
                    {
                        "id": str(v.id),
                        "purpose": v.purpose,
                        "purpose_category": v.purpose_category,
                        "status": v.status,
                        "scheduled_date": v.scheduled_date.isoformat() if v.scheduled_date else None,
                        "check_in_time": v.check_in_time.isoformat() if v.check_in_time else None,
                        "check_out_time": v.check_out_time.isoformat() if v.check_out_time else None,
                        "created_at": v.created_at.isoformat(),
                    }
                    for v in visits_qs[:25]
                ],
            },
            status=status.HTTP_200_OK,
        )
