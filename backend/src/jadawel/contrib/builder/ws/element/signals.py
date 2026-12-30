from typing import List, Optional

from django.contrib.auth.models import AbstractUser
from django.db import transaction
from django.dispatch import receiver

from jadawel.contrib.builder.api.elements.serializers import ElementSerializer
from jadawel.contrib.builder.api.workflow_actions.serializers import (
    BuilderWorkflowActionSerializer,
)
from jadawel.contrib.builder.elements import signals as element_signals
from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.elements.object_scopes import BuilderElementObjectScopeType
from jadawel.contrib.builder.elements.operations import (
    ListElementsPageOperationType,
    ReadElementOperationType,
)
from jadawel.contrib.builder.elements.registries import element_type_registry
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.pages.object_scopes import BuilderPageObjectScopeType
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.contrib.builder.workflow_actions.registries import (
    builder_workflow_action_type_registry,
)
from jadawel.core.utils import generate_hash
from jadawel.ws.tasks import broadcast_to_group, broadcast_to_permitted_users


@receiver(element_signals.element_created)
def element_created(
    sender, element: Element, user: AbstractUser, before_id=None, **kwargs
):
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            element.page.builder.workspace_id,
            ReadElementOperationType.type,
            BuilderElementObjectScopeType.type,
            element.id,
            {
                "type": "element_created",
                "element": element_type_registry.get_serializer(
                    element, ElementSerializer
                ).data,
                "before_id": before_id,
            },
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(element_signals.elements_created)
def elements_created(
    sender,
    elements: List[Element],
    page: Page,
    user: AbstractUser,
    workflow_actions: Optional[List[BuilderWorkflowAction]] = None,
    **kwargs,
):
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            page.builder.workspace_id,
            ListElementsPageOperationType.type,
            BuilderPageObjectScopeType.type,
            page.id,
            {
                "type": "elements_created",
                "page_id": page.id,
                "elements": [
                    element_type_registry.get_serializer(
                        element, ElementSerializer
                    ).data
                    for element in elements
                ],
                "workflow_actions": [
                    builder_workflow_action_type_registry.get_serializer(
                        workflow_action, BuilderWorkflowActionSerializer
                    ).data
                    for workflow_action in workflow_actions or []
                ],
            },
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(element_signals.element_updated)
def element_updated(sender, element: Element, user: AbstractUser, **kwargs):
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            element.page.builder.workspace_id,
            ReadElementOperationType.type,
            BuilderElementObjectScopeType.type,
            element.id,
            {
                "type": "element_updated",
                "element": element_type_registry.get_serializer(
                    element, ElementSerializer
                ).data,
            },
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(element_signals.element_moved)
def element_moved(
    sender,
    element: Element,
    before: Element,
    user: AbstractUser,
    source_page_id: Optional[int] = None,
    **kwargs,
):
    def get_moved_elements():
        """
        The element first, followed by what is inside it, so that a client can move them
        together to another page.
        """

        handler = ElementHandler()
        descendant_ids = handler.get_descendant_ids(element)
        descendants = {
            descendant.id: descendant
            for descendant in handler.get_elements(
                element.page, Element.objects.filter(id__in=descendant_ids)
            )
        }
        return [
            element_type_registry.get_serializer(moved, ElementSerializer).data
            for moved in [element, *(descendants[id] for id in descendant_ids)]
        ]

    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            element.page.builder.workspace_id,
            ReadElementOperationType.type,
            BuilderElementObjectScopeType.type,
            element.id,
            {
                "type": "element_moved",
                "element_id": element.id,
                "before_id": before.id if before else None,
                "parent_element_id": element.parent_element_id,
                "place_in_container": element.place_in_container,
                "page_id": element.page.id,
                "source_page_id": source_page_id or element.page_id,
                "elements": get_moved_elements(),
            },
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(element_signals.element_deleted)
def element_deleted(
    sender,
    page: Page,
    element_id: int,
    user: AbstractUser,
    descendant_ids: Optional[List[int]] = None,
    **kwargs,
):
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            page.builder.workspace_id,
            ListElementsPageOperationType.type,
            BuilderPageObjectScopeType.type,
            page.id,
            {
                "type": "element_deleted",
                "element_id": element_id,
                # The element comes last, after everything inside it.
                "element_ids": [*reversed(descendant_ids or []), element_id],
                "page_id": page.id,
            },
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(element_signals.element_orders_recalculated)
def element_orders_recalculated(
    sender, page: Page, user: AbstractUser = None, **kwargs
):
    transaction.on_commit(
        lambda: broadcast_to_group.delay(
            page.builder.workspace_id,
            {
                "type": "element_orders_recalculated",
                # A user might also not have access to the page itself
                "page_id": generate_hash(page.id),
            },
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(element_signals.elements_moved)
def elements_moved(
    sender, page: Page, elements: List[Element], user: AbstractUser = None, **kwargs
):
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            page.builder.workspace_id,
            ListElementsPageOperationType.type,
            BuilderPageObjectScopeType.type,
            page.id,
            {
                "type": "elements_moved",
                "page_id": page.id,
                "elements": [
                    element_type_registry.get_serializer(
                        element, ElementSerializer
                    ).data
                    for element in elements
                ],
            },
            getattr(user, "web_socket_id", None),
        )
    )
