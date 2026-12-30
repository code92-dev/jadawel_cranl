from django.db import transaction

from jadawel.contrib.builder.action_scopes import (
    PageActionScopeType,
    SharedPageActionScopeType,
)
from jadawel.core.action.handler import ActionHandler
from jadawel.core.action.scopes import ApplicationActionScopeType
from jadawel.core.cache import local_cache

SESSION = "session-of-the-editor"


def get_scopes(page):
    """
    The scopes the editor sends while a page is open.
    """

    return [
        ApplicationActionScopeType.value(page.builder_id),
        PageActionScopeType.value(page.id),
        SharedPageActionScopeType.value(page.builder.shared_page.id),
    ]


def undo(user, page, session=SESSION):
    with transaction.atomic():
        actions = ActionHandler.undo(user, get_scopes(page), session)
    assert actions, "There was nothing to undo."
    for action in actions:
        assert action.error is None, action.error
    return actions


def redo(user, page, session=SESSION):
    with transaction.atomic():
        actions = ActionHandler.redo(user, get_scopes(page), session)
    assert actions, "There was nothing to redo."
    for action in actions:
        assert action.error is None, action.error
    return actions


def remove_from_workspace(user, workspace):
    workspace.workspaceuser_set.filter(user=user).delete()


def undo_fails(user, page, session=SESSION):
    # The user and a cache remember during a request that somebody is in the
    # workspace, and the undo is another request.
    local_cache.clear()
    user = type(user).objects.get(id=user.id)
    with transaction.atomic():
        actions = ActionHandler.undo(user, get_scopes(page), session)
    assert actions, "There was nothing to undo."
    assert all(action.error for action in actions)
    return actions
