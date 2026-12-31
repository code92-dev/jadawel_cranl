from django.conf import settings
from django.db import models
from django.db.models import Q

from arabase.views.constants import DEFAULT_ROW_LIMIT
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.views.models import View
from jadawel.core.mixins import CreatedAndUpdatedOnMixin, HierarchicalModelMixin


class HtmlPageView(View):
    """A view whose body is an HTML document rather than a built-in layout.

    The document is authored by an AI over MCP (see ``arabase.mcp.page``) and is
    rendered inside a sandboxed iframe, never on the app's own origin. It is a
    real view, so it inherits filters, sorts and — via ``View`` — the public slug
    and password that make ``can_share`` work exactly like a form's.
    """

    field_options = models.ManyToManyField(Field, through="HtmlPageViewFieldOptions")
    html = models.TextField(
        blank=True,
        help_text="The HTML document that is rendered for this view.",
    )
    allow_external_resources = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "When true the page may load scripts, styles and fonts from the "
            "configured CDN allowlist. Network requests from the page stay "
            "blocked either way."
        ),
    )
    row_limit = models.PositiveIntegerField(
        default=DEFAULT_ROW_LIMIT,
        db_default=DEFAULT_ROW_LIMIT,
        help_text="How many rows are handed to the page when it renders.",
    )


class HtmlPageViewFieldOptionsManager(models.Manager):
    """A trashed view keeps its field options, so filter them out here.

    Mirrors ``GalleryViewFieldOptionsManager``.
    """

    def get_queryset(self):
        trashed_Q = Q(html_page_view__trashed=True) | Q(field__trashed=True)
        return super().get_queryset().filter(~trashed_Q)


class HtmlPageViewFieldOptions(HierarchicalModelMixin, models.Model):
    objects = HtmlPageViewFieldOptionsManager()
    objects_and_trash = models.Manager()

    html_page_view = models.ForeignKey(HtmlPageView, on_delete=models.CASCADE)
    field = models.ForeignKey(Field, on_delete=models.CASCADE)
    # Unlike the gallery's card, a page is code written against the row shape:
    # the author is better served by every field being present and hiding the
    # ones they do not want than by having to reveal each one first.
    hidden = models.BooleanField(
        default=False,
        help_text="Whether the field is withheld from the page's data feed.",
    )
    # The default is the maximum value of the small integer field because a
    # newly created field must always sort last.
    order = models.SmallIntegerField(
        default=32767,
        help_text="The order the field has in the page's data feed. Lower is first.",
    )

    def get_parent(self):
        return self.html_page_view

    class Meta:
        ordering = ("order", "field_id")
        unique_together = ("html_page_view", "field")


class HtmlPageViewRevision(
    HierarchicalModelMixin, CreatedAndUpdatedOnMixin, models.Model
):
    """A previous version of a page's HTML.

    Only the last :data:`~arabase.views.constants.MAX_REVISIONS` are kept. The
    author is nullable because a revision outlives the account that wrote it.
    """

    html_page_view = models.ForeignKey(
        HtmlPageView,
        on_delete=models.CASCADE,
        related_name="revisions",
    )
    html = models.TextField(
        blank=True,
        help_text="The HTML this page had before the change that created this row.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        help_text="The user who replaced this version, if they still exist.",
    )
    app_manifest = models.JSONField(
        null=True,
        blank=True,
        help_text=(
            "What this version asked to be allowed. Kept so a restore can ask for "
            "it again; it is never an approval."
        ),
    )

    def get_parent(self):
        return self.html_page_view

    class Meta:
        ordering = ("-created_on", "-id")


# The kit's colours a page is drawn in. A page keeps the look it was made with, so a
# new default never repaints an app people already use.
LOOK_MONO = "mono"
LOOK_SAGE = "sage"
PAGE_LOOKS = [(LOOK_MONO, "Black and white"), (LOOK_SAGE, "Sage")]


class PageApp(CreatedAndUpdatedOnMixin, models.Model):
    """What an interactive page asks for, and what a person allowed it.

    A page without this row is view-only. The request is written by whoever can
    edit the page, usually an assistant. Only the approved manifest is ever
    enforced, only for the exact document in ``approved_digest``, and only as far
    as the person using the page and the approver both still reach
    (``arabase.views.app.access``).
    """

    view = models.OneToOneField(
        HtmlPageView, on_delete=models.CASCADE, related_name="page_app"
    )
    look = models.CharField(
        max_length=16,
        choices=PAGE_LOOKS,
        default=LOOK_MONO,
        db_default=LOOK_MONO,
        help_text="The kit's colours this page is drawn in.",
    )
    requested_manifest = models.JSONField()
    requested_version = models.PositiveIntegerField(default=1)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    requested_at = models.DateTimeField()
    requested_via = models.CharField(
        max_length=16, help_text="Where the request came from: mcp, sanad or copy."
    )
    approved_manifest = models.JSONField(null=True)
    approved_version = models.PositiveIntegerField(null=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    approved_at = models.DateTimeField(null=True)
    approved_digest = models.CharField(
        max_length=64,
        blank=True,
        help_text="SHA-256 of the document the approval is for.",
    )
    withdrawn_at = models.DateTimeField(
        null=True,
        help_text="When a person took the approval back. Until a person approves again, "
        "nothing else may.",
    )
    revision = models.PositiveIntegerField(
        default=1, help_text="Raised by every change, so an open page loads it again."
    )


class PageAppWrite(models.Model):
    """One save from a page, remembered so repeating it saves nothing twice.

    Unique per person: somebody else's id says nothing about this person's save.
    """

    view = models.ForeignKey(
        HtmlPageView, on_delete=models.CASCADE, related_name="app_writes"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    request_id = models.CharField(max_length=64)
    digest = models.CharField(max_length=64)
    row_id = models.PositiveBigIntegerField(null=True)
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "view", "request_id"),
                name="arabase_unique_page_app_write",
            )
        ]
