from django.db import models


class HistoryStatusChoices(models.TextChoices):
    SUCCESS = "success"
    ERROR = "error"
    DISABLED = "disabled"
    STARTED = "started"
    # The run was stopped on request before all of its nodes were dispatched.
    CANCELLED = "cancelled"
    # An attempt of a node that failed and that is followed by another attempt.
    RETRIED = "retried"
    # A node that goes on later. Its run stays `STARTED`.
    WAITING = "waiting"
