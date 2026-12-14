"""API views for Gemini-powered visitor extraction, purpose classification, and note summarization."""

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import DenyAuditorWrites
from apps.accounts.throttles import AIExtractRateThrottle, PresenceRateThrottle
from apps.auditlogs.models import AuditLog
from apps.visitors.photo_services import (
    purge_expired_temporary_images,
    save_temporary_image,
    strip_image_metadata,
)
from apps.visitors.services import extract_client_ip

from .auto_pipeline import process_visitor_capture
from .gemini_service import (
    analyze_visitor_image,
    classify_purpose,
    extract_visitor_details,
    summarize_notes,
)
from .presence_detector import detect_person_presence_from_bytes, get_detector_status
from .serializers import (
    AnalyzeVisitorImageSerializer,
    ClassifyPurposeSerializer,
    ExtractVisitorDetailsSerializer,
    ProcessVisitorCaptureSerializer,
    SummarizeNotesSerializer,
)


class ExtractVisitorDetailsView(APIView):
    """
    Extract structured visitor fields from guest/staff speech transcript or text.
    Output always requires confirmation (needs_confirmation=True) and is never persisted directly.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AIExtractRateThrottle]

    def post(self, request):
        if (
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.AUDITOR
        ):
            return Response(
                {"detail": "Auditors do not have permission to invoke AI extraction."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ExtractVisitorDetailsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        result = extract_visitor_details(
            data["text"],
            language=data["language"],
            existing_fields=data["existing_fields"],
            existing_sources=data["existing_sources"],
            input_source=data["input_source"],
        )
        return Response(result, status=status.HTTP_200_OK)


class ClassifyPurposeView(APIView):
    """Classify a visitor's stated purpose into a standard Visit.PurposeCategory."""

    permission_classes = [IsAuthenticated, DenyAuditorWrites]

    def post(self, request):
        serializer = ClassifyPurposeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = classify_purpose(serializer.validated_data["purpose"])
        return Response(result, status=status.HTTP_200_OK)


class SummarizeNotesView(APIView):
    """Summarize visitor/staff follow-up notes without adding unstated facts."""

    permission_classes = [IsAuthenticated, DenyAuditorWrites]

    def post(self, request):
        serializer = SummarizeNotesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        result = summarize_notes(
            data["notes"],
            visit_purpose=data["visit_purpose"],
        )
        return Response(result, status=status.HTTP_200_OK)


class AnalyzeVisitorImageView(APIView):
    """
    Analyze a guest-captured image via Gemini Vision with strict privacy guards:
    - Requires explicit photo_processing_consent=True.
    - Strips EXIF/metadata before processing.
    - Deletes temporary image immediately unless separate photo_storage_consent=True.
    - Never logs image bytes or raw OCR PII.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AIExtractRateThrottle]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        if (
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.AUDITOR
        ):
            return Response(
                {"detail": "Auditors do not have permission to invoke AI image analysis."},
                status=status.HTTP_403_FORBIDDEN,
            )

        purge_expired_temporary_images()

        serializer = AnalyzeVisitorImageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            stripped_bytes, ext, mime_type = strip_image_metadata(data["image"])
        except DjangoValidationError as exc:
            msg = exc.messages[0] if exc.messages else "Invalid or unsupported image file."
            return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        actor = request.user if request.user and request.user.is_authenticated else None
        ip_addr = extract_client_ip(request)

        AuditLog.objects.create(
            user=actor,
            action="CAMERA_IMAGE_CAPTURED",
            entity_type="CameraSession",
            entity_id="kiosk-capture",
            metadata={
                "mime_type": mime_type,
                "byte_size": len(stripped_bytes),
                "photo_processing_consent": True,
                "document_processing_consent": bool(data["document_processing_consent"]),
                "photo_storage_consent": bool(data["photo_storage_consent"]),
            },
            ip_address=ip_addr,
        )

        analysis = analyze_visitor_image(
            image_bytes=stripped_bytes,
            mime_type=mime_type,
            document_processing_consent=bool(data["document_processing_consent"]),
            language=data["language"],
        )

        AuditLog.objects.create(
            user=actor,
            action="GEMINI_IMAGE_ANALYZED",
            entity_type="CameraSession",
            entity_id="kiosk-capture",
            metadata={
                "face_detected": analysis["face_detected"],
                "document_detected": analysis["document_detected"],
                "image_quality": analysis["image_quality"],
                "fallback_used": analysis["fallback_used"],
            },
            ip_address=ip_addr,
        )

        temp_info = None
        if data["photo_storage_consent"]:
            temp_info = save_temporary_image(
                stripped_bytes=stripped_bytes,
                ext=ext,
                actor=actor,
                ip_address=ip_addr,
            )
        else:
            AuditLog.objects.create(
                user=actor,
                action="TEMPORARY_IMAGE_DELETED",
                entity_type="CameraSession",
                entity_id="kiosk-capture",
                metadata={"reason": "auto_deleted_no_storage_consent"},
                ip_address=ip_addr,
            )

        analysis["temporary_image_deleted"] = temp_info is None
        analysis["temporary_image_id"] = temp_info["temporary_image_id"] if temp_info else None
        analysis["temporary_image_token"] = temp_info["temporary_image_token"] if temp_info else None
        analysis["temporary_image_expires_at"] = temp_info["expires_at"] if temp_info else None
        return Response(analysis, status=status.HTTP_200_OK)


class ProcessVisitorCaptureView(APIView):
    """
    Automatic <=120-second consented visitor capture verification pipeline:
    validates consent & image -> verifies QR / DB -> invokes Gemini Vision if needed -> returns SUCCESS / NOT_FOUND.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AIExtractRateThrottle]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        if (
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.AUDITOR
        ):
            return Response(
                {"detail": "Auditors do not have permission to invoke capture processing."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ProcessVisitorCaptureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            payload, http_status = process_visitor_capture(
                uploaded_image=data["image"],
                photo_consent=bool(data["photo_consent"]),
                qr_token=data.get("qr_token", ""),
                visitor_id=data.get("visitor_id", ""),
                photo_storage_consent=bool(data.get("photo_storage_consent", False)),
                actor=request.user,
                ip_address=extract_client_ip(request),
            )
        except DjangoValidationError as exc:
            msg = exc.messages[0] if exc.messages else "Invalid or unconsented capture request."
            return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        return Response(payload, status=http_status)


class DetectPersonPresenceView(APIView):
    """
    Lightweight non-identifying person-presence endpoint using OpenCV HOG/UpperBody/Face presence
    (or Pillow fallback). GET returns loaded model status; POST detects presence in a single frame.
    """

    permission_classes = [AllowAny]
    throttle_classes = [PresenceRateThrottle]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        return Response(get_detector_status(), status=status.HTTP_200_OK)

    def post(self, request):
        if (
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.AUDITOR
        ):
            return Response(
                {"detail": "Auditors do not have permission to invoke camera presence detection."},
                status=status.HTTP_403_FORBIDDEN,
            )

        uploaded_frame = request.FILES.get("image")
        if uploaded_frame is None:
            return Response(
                {"detail": "Provide a camera frame in the 'image' field."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            stripped_bytes, _ext, _mime = strip_image_metadata(uploaded_frame)
        except DjangoValidationError as exc:
            msg = exc.messages[0] if exc.messages else "Invalid or unsupported image frame."
            return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        result = detect_person_presence_from_bytes(stripped_bytes)
        return Response(result, status=status.HTTP_200_OK)
