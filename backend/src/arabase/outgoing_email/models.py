from django.db import models
from django.utils import timezone


class OutgoingEmail(models.Model):
    """
    One email that waits to be sent, or that was handed to the mail server a short
    while ago. A sent row is kept for an hour because the rows are also what the
    sending limit counts.
    """

    class Status(models.TextChoices):
        QUEUED = "queued"
        SENDING = "sending"
        SENT = "sent"
        FAILED = "failed"

    status = models.CharField(
        max_length=8, choices=Status.choices, default=Status.QUEUED
    )
    priority = models.PositiveSmallIntegerField(help_text="Lower goes first.")
    sealed_message = models.TextField(
        blank=True,
        help_text=(
            "The message, sealed because it can hold a password reset link. Emptied "
            "once the email is sent or given up on."
        ),
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    created_on = models.DateTimeField(default=timezone.now)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_attempt_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=500, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=("priority", "id"),
                name="arabase_email_waiting_idx",
                condition=models.Q(status__in=("queued", "sending")),
            ),
            models.Index(
                fields=("last_attempt_at",), name="arabase_email_attempted_idx"
            ),
        ]
