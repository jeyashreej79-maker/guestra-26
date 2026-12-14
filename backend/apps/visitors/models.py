import uuid

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

phone_validator = RegexValidator(
    regex=r"^\+?[0-9\s\-()]{7,20}$",
    message="Enter a valid phone number (7 to 20 digits/characters).",
)


class Visitor(models.Model):
    """Guest profile stored only with explicit data-processing consent."""

    class ProfileSource(models.TextChoices):
        GUEST_TYPED = "GUEST_TYPED", "Guest Typed"
        GUEST_SPOKEN = "GUEST_SPOKEN", "Guest Spoken"
        GEMINI_EXTRACTED = "GEMINI_EXTRACTED", "Gemini Extracted"
        STAFF_ENTERED = "STAFF_ENTERED", "Staff Entered"
        GOOGLE_OAUTH = "GOOGLE_OAUTH", "Google OAuth"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        PENDING_DELETION = "PENDING_DELETION", "Pending Deletion"
        ANONYMIZED = "ANONYMIZED", "Anonymized"
        INACTIVE = "INACTIVE", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(
        max_length=32,
        blank=True,
        default="",
        validators=[phone_validator],
    )
    organization = models.CharField(max_length=200, blank=True, default="")
    host_name = models.CharField(max_length=200)
    profile_source = models.CharField(
        max_length=30,
        choices=ProfileSource.choices,
        default=ProfileSource.GUEST_TYPED,
    )
    field_sources = models.JSONField(default=dict, blank=True)
    photo_path = models.CharField(max_length=500, blank=True, default="")
    photo_consent = models.BooleanField(default=False)
    data_processing_consent = models.BooleanField(default=False)
    status = models.CharField(
        max_length=30,
        choices=Status.choices,
        default=Status.ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["full_name"], name="visitor_full_name_idx"),
            models.Index(fields=["email"], name="visitor_email_idx"),
            models.Index(fields=["phone"], name="visitor_phone_idx"),
            models.Index(fields=["organization"], name="visitor_org_idx"),
            models.Index(fields=["host_name"], name="visitor_host_idx"),
            models.Index(fields=["status"], name="visitor_status_idx"),
            models.Index(fields=["created_at"], name="visitor_created_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(photo_path="") | Q(photo_consent=True),
                name="visitor_photo_requires_consent",
            ),
            models.CheckConstraint(
                condition=Q(data_processing_consent=True) | Q(status="ANONYMIZED"),
                name="visitor_requires_data_consent_unless_anonymized",
            ),
        ]

    def clean(self):
        super().clean()
        if not self.full_name or not self.full_name.strip():
            raise ValidationError({"full_name": "Full name cannot be blank."})
        if not self.host_name or not self.host_name.strip():
            raise ValidationError({"host_name": "Host name cannot be blank."})
        if self.email:
            self.email = self.email.strip().lower()
        if isinstance(self.field_sources, dict):
            invalid_sources = [
                source
                for source in self.field_sources.values()
                if source not in self.ProfileSource.values
            ]
            if invalid_sources:
                raise ValidationError(
                    {"field_sources": f"Invalid field source value(s): {', '.join(invalid_sources)}"}
                )
        if self.photo_path and not self.photo_consent:
            raise ValidationError(
                {"photo_consent": "Photo consent is required when a photo path is stored."}
            )
        if not self.data_processing_consent and self.status != self.Status.ANONYMIZED:
            raise ValidationError(
                {
                    "data_processing_consent": (
                        "Explicit data processing consent is required before storing visitor details."
                    )
                }
            )

    def __str__(self):
        if self.status == self.Status.ANONYMIZED:
            return f"Anonymized Visitor ({self.id})"
        return f"{self.full_name} ({self.organization or 'Independent'})"
