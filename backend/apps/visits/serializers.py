"""Serializers for visit listing, detail inspection, and lifecycle actions."""

from rest_framework import serializers

from apps.qrpasses.serializers import QRPassSummarySerializer
from apps.visitors.models import Visitor
from apps.visitors.serializers import ConsentSummarySerializer, VisitorDetailSerializer

from .models import Visit


class CompactVisitorSerializer(serializers.ModelSerializer):
    """Compact visitor summary embedded in visit queue responses."""

    class Meta:
        model = Visitor
        fields = (
            "id",
            "full_name",
            "email",
            "phone",
            "organization",
            "host_name",
            "profile_source",
            "photo_consent",
            "data_processing_consent",
            "status",
        )
        read_only_fields = fields


class VisitListSerializer(serializers.ModelSerializer):
    """List serializer for visits in the Admin/Security/Staff portal."""

    visitor = CompactVisitorSerializer(read_only=True)
    active_qr_pass = serializers.SerializerMethodField()

    class Meta:
        model = Visit
        fields = (
            "id",
            "visitor",
            "purpose",
            "purpose_category",
            "follow_up_notes",
            "ai_summary",
            "scheduled_date",
            "check_in_time",
            "check_out_time",
            "status",
            "active_qr_pass",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_active_qr_pass(self, obj: Visit):
        latest = obj.qr_passes.order_by("-issued_at").first()
        if not latest:
            return None
        return QRPassSummarySerializer(latest).data


class VisitDetailSerializer(serializers.ModelSerializer):
    """Detailed visit serializer with full visitor profile, consents, and QR passes."""

    visitor = VisitorDetailSerializer(read_only=True)
    qr_passes = serializers.SerializerMethodField()
    consents = serializers.SerializerMethodField()

    class Meta:
        model = Visit
        fields = (
            "id",
            "visitor",
            "purpose",
            "purpose_category",
            "follow_up_notes",
            "ai_summary",
            "scheduled_date",
            "check_in_time",
            "check_out_time",
            "status",
            "qr_passes",
            "consents",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_qr_passes(self, obj: Visit):
        return QRPassSummarySerializer(obj.qr_passes.order_by("-issued_at"), many=True).data

    def get_consents(self, obj: Visit):
        return ConsentSummarySerializer(obj.visitor.consents.order_by("-consent_timestamp"), many=True).data


class VisitApproveSerializer(serializers.Serializer):
    """Validates optional parameters when approving a visit."""

    issue_qr = serializers.BooleanField(required=False, default=True)
    expires_hours = serializers.IntegerField(required=False, default=12, min_value=1, max_value=168)
    follow_up_notes = serializers.CharField(required=False, allow_blank=True, default=None, allow_null=True)
    ai_summary = serializers.CharField(required=False, allow_blank=True, default=None, allow_null=True)
    scheduled_date = serializers.DateField(required=False, allow_null=True, default=None)


class VisitRejectSerializer(serializers.Serializer):
    """Validates optional rejection reason."""

    reason = serializers.CharField(required=False, allow_blank=True, default="")


class VisitCheckoutSerializer(serializers.Serializer):
    """Validates optional follow-up notes on visitor check-out."""

    follow_up_notes = serializers.CharField(required=False, allow_blank=True, default=None, allow_null=True)
