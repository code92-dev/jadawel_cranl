"""Telling open windows that a page changed outside the normal view update."""

from copy import copy

from django.contrib.auth.models import AbstractUser
from django.db import transaction

from arabase.views.models import HtmlPageView
from jadawel.contrib.database.views.signals import view_updated


def announce_page_change(user: AbstractUser, view_id: int) -> None:
    """Send ``view_updated`` once the current change is saved for good.

    It is the signal of every other view update, so the same people get the same
    payload: who listens to the table, never the public link. The page is read again
    after the commit: what follows the HTML in one change, like a new request or an
    approval that is carried over, must be in it.

    Also the window that made the change gets it, because these changes don't
    answer with the page.
    """

    user = copy(user)
    user.web_socket_id = None

    @transaction.atomic
    def send():
        view = (
            HtmlPageView.objects.select_related("table__database__workspace")
            .filter(id=view_id)
            .first()
        )
        if view is not None:
            view_updated.send(HtmlPageView, view=view, user=user, old_view=view)

    # The change is saved: a failure here must not be reported as its failure.
    transaction.on_commit(send, robust=True)
