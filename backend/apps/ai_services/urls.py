"""URL routes for Gemini AI services."""

from django.urls import path

from .views import (
    AnalyzeVisitorImageView,
    ClassifyPurposeView,
    DetectPersonPresenceView,
    ExtractVisitorDetailsView,
    ProcessVisitorCaptureView,
    SummarizeNotesView,
)

urlpatterns = [
    path(
        "extract-visitor-details/",
        ExtractVisitorDetailsView.as_view(),
        name="ai-extract-visitor-details",
    ),
    path(
        "analyze-visitor-image/",
        AnalyzeVisitorImageView.as_view(),
        name="ai-analyze-visitor-image",
    ),
    path(
        "process-visitor-capture/",
        ProcessVisitorCaptureView.as_view(),
        name="ai-process-visitor-capture",
    ),
    path(
        "detect-person-presence/",
        DetectPersonPresenceView.as_view(),
        name="ai-detect-person-presence",
    ),
    path(
        "classify-purpose/",
        ClassifyPurposeView.as_view(),
        name="ai-classify-purpose",
    ),
    path(
        "summarize-notes/",
        SummarizeNotesView.as_view(),
        name="ai-summarize-notes",
    ),
]
