"""API views for visit listing, inspection, approval, rejection, check-in, and check-out."""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import (
    CanApproveVisitors,
    CanCheckInOutVisitors,
    DenyAuditorWrites,
)
from apps.qrpasses.serializers import QRPassSummarySerializer
from apps.visitors.services import extract_client_ip, find_possible_duplicates

from .models import Visit
from .serializers import (
    VisitApproveSerializer,
    VisitCheckoutSerializer,
    VisitDetailSerializer,
    VisitListSerializer,
    VisitRejectSerializer,
)
from .services import (
    SECURITY_VISIBLE_VISIT_STATUSES,
    approve_visit,
    checkin_visit,
    checkout_visit,
    reject_visit,
)


class VisitListView(APIView):
    """List visits with role-scoped visibility and filter support."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        if not user.is_active:
            return Response(status=status.HTTP_403_FORBIDDEN)

        qs = Visit.objects.select_related("visitor").prefetch_related("qr_passes").all()

        if user.role == User.Role.SECURITY_STAFF:
            qs = qs.filter(status__in=SECURITY_VISIBLE_VISIT_STATUSES)
        elif user.role not in (User.Role.ADMIN, User.Role.LAB_STAFF, User.Role.AUDITOR):
            return Response(status=status.HTTP_403_FORBIDDEN)

        visit_status = request.query_params.get("status", "").strip().upper()
        if visit_status:
            if visit_status not in Visit.Status.values:
                return Response(
                    {"detail": f"Invalid status filter '{visit_status}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(status=visit_status)

        category = request.query_params.get("purpose_category", "").strip().upper()
        if category:
            qs = qs.filter(purpose_category=category)

        search = request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(visitor__full_name__icontains=search)
                | Q(visitor__organization__icontains=search)
                | Q(visitor__host_name__icontains=search)
                | Q(purpose__icontains=search)
            )

        date_from = request.query_params.get("date_from", "").strip()
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)

        date_to = request.query_params.get("date_to", "").strip()
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        results = VisitListSerializer(qs[:100], many=True).data
        return Response(
            {
                "count": qs.count(),
                "results": results,
            },
            status=status.HTTP_200_OK,
        )


class VisitDetailView(APIView):
    """Retrieve a single visit with visitor profile, consents, duplicates, and QR passes."""

    permission_classes = [IsAuthenticated]

    def get(self, request, visit_id):
        user = request.user
        if not user.is_active:
            return Response(status=status.HTTP_403_FORBIDDEN)

        visit = (
            Visit.objects.select_related("visitor")
            .prefetch_related("qr_passes", "visitor__consents")
            .filter(id=visit_id)
            .first()
        )
        if not visit:
            return Response({"detail": "Visit not found."}, status=status.HTTP_404_NOT_FOUND)

        if user.role == User.Role.SECURITY_STAFF:
            if visit.status not in SECURITY_VISIBLE_VISIT_STATUSES:
                return Response(
                    {"detail": "Security staff can only view approved or active visits."},
                    status=status.HTTP_403_FORBIDDEN,
                )
        elif user.role not in (User.Role.ADMIN, User.Role.LAB_STAFF, User.Role.AUDITOR):
            return Response(status=status.HTTP_403_FORBIDDEN)

        data = VisitDetailSerializer(visit).data
        if user.role != User.Role.SECURITY_STAFF:
            data["possible_duplicates"] = find_possible_duplicates(
                full_name=visit.visitor.full_name,
                email=visit.visitor.email,
                phone=visit.visitor.phone,
                organization=visit.visitor.organization,
                exclude_visitor_id=visit.visitor_id,
            )
        else:
            data["possible_duplicates"] = []

        return Response(data, status=status.HTTP_200_OK)


class VisitApproveView(APIView):
    """Approve a PENDING visit and optionally issue a signed QR pass (Admin only)."""

    permission_classes = [CanApproveVisitors, DenyAuditorWrites]

    def post(self, request, visit_id):
        visit = Visit.objects.select_related("visitor").filter(id=visit_id).first()
        if not visit:
            return Response({"detail": "Visit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = VisitApproveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data

        try:
            updated_visit, qr_pass = approve_visit(
                visit=visit,
                actor=request.user,
                issue_qr=params["issue_qr"],
                expires_hours=params["expires_hours"],
                follow_up_notes=params["follow_up_notes"],
                ai_summary=params["ai_summary"],
                scheduled_date=params["scheduled_date"],
                ip_address=extract_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if exc.messages else "Cannot approve visit."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payload = {
            "visit": VisitDetailSerializer(updated_visit).data,
            "qr_pass": None,
        }
        if qr_pass:
            qr_data = QRPassSummarySerializer(qr_pass).data
            qr_data["secure_token"] = qr_pass.secure_token
            payload["qr_pass"] = qr_data

        return Response(payload, status=status.HTTP_200_OK)


class VisitRejectView(APIView):
    """Reject a PENDING visit (Admin only)."""

    permission_classes = [CanApproveVisitors, DenyAuditorWrites]

    def post(self, request, visit_id):
        visit = Visit.objects.select_related("visitor").filter(id=visit_id).first()
        if not visit:
            return Response({"detail": "Visit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = VisitRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            updated_visit = reject_visit(
                visit=visit,
                actor=request.user,
                reason=serializer.validated_data["reason"],
                ip_address=extract_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if exc.messages else "Cannot reject visit."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"visit": VisitDetailSerializer(updated_visit).data},
            status=status.HTTP_200_OK,
        )


class VisitCheckInView(APIView):
    """Check in an APPROVED visit (Admin or Security Staff)."""

    permission_classes = [CanCheckInOutVisitors, DenyAuditorWrites]

    def post(self, request, visit_id):
        visit = Visit.objects.select_related("visitor").filter(id=visit_id).first()
        if not visit:
            return Response({"detail": "Visit not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            updated_visit = checkin_visit(
                visit=visit,
                actor=request.user,
                ip_address=extract_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if exc.messages else "Cannot check in visit."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"visit": VisitDetailSerializer(updated_visit).data},
            status=status.HTTP_200_OK,
        )


class VisitCheckOutView(APIView):
    """Check out a CHECKED_IN visit (Admin or Security Staff)."""

    permission_classes = [CanCheckInOutVisitors, DenyAuditorWrites]

    def post(self, request, visit_id):
        visit = Visit.objects.select_related("visitor").filter(id=visit_id).first()
        if not visit:
            return Response({"detail": "Visit not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = VisitCheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            updated_visit = checkout_visit(
                visit=visit,
                actor=request.user,
                follow_up_notes=serializer.validated_data["follow_up_notes"],
                ip_address=extract_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if exc.messages else "Cannot check out visit."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"visit": VisitDetailSerializer(updated_visit).data},
            status=status.HTTP_200_OK,
        )
