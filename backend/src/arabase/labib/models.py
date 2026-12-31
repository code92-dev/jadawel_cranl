"""Which Jadawel account belongs to which Labib account, and which connections are
Labib's."""

from django.conf import settings
from django.db import models

from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mixins import CreatedAndUpdatedOnMixin


class LabibAccount(CreatedAndUpdatedOnMixin, models.Model):
    """A Jadawel account whose person also signs in with their Labib account."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="labib_account",
    )
    labib_id = models.CharField(
        max_length=64, unique=True, help_text="The account's id at Labib."
    )


class LabibConnection(CreatedAndUpdatedOnMixin, models.Model):
    """Marks a connection that Labib's server vouched for. Any app can call itself
    Labib, so the name of a connection says nothing."""

    endpoint = models.OneToOneField(
        MCPEndpoint, on_delete=models.CASCADE, related_name="labib_connection"
    )
