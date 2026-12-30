from typing import Optional

from django.contrib.contenttypes.models import ContentType
from django.db import models

from jadawel.contrib.builder.elements.models import Element, NavigationElementMixin
from jadawel.contrib.builder.pages.models import Page
from jadawel.core.formula.field import FormulaField
from jadawel.core.managers import NoTrashManager
from jadawel.core.mixins import OrderableMixin, TrashableModelMixin
from jadawel.core.registry import ModelRegistryMixin
from jadawel.core.services.models import Service
from jadawel.core.workflow_actions.models import WorkflowAction


class EventTypes(models.TextChoices):
    CLICK = "click"
    SUBMIT = "submit"
    AFTER_LOGIN = "after_login"


class BuilderWorkflowActionManager(NoTrashManager):
    """
    Default manager of the workflow actions. Excludes the ones that are trashed and the
    ones of a trashed page or element.
    """

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(page__trashed=False)
            # Not `filter(element__trashed=False)`, which would drop the actions of
            # the page, as they have no element.
            .exclude(element__trashed=True)
        )


class BuilderWorkflowAction(
    WorkflowAction,
    TrashableModelMixin,
    OrderableMixin,
):
    # Has a database default because the version that doesn't know this column still
    # creates workflow actions during a deployment.
    trashed = models.BooleanField(default=False, db_default=False, db_index=True)

    objects = BuilderWorkflowActionManager()

    order = models.PositiveIntegerField()
    content_type = models.ForeignKey(
        ContentType,
        verbose_name="content type",
        related_name="builder_workflow_actions",
        on_delete=models.CASCADE,
    )
    event = models.CharField(
        max_length=60,
        help_text="The event that triggers the execution",
    )
    page = models.ForeignKey(Page, on_delete=models.CASCADE)
    element = models.ForeignKey(
        Element, on_delete=models.CASCADE, null=True, default=None
    )

    @classmethod
    def is_dynamic_event(cls, event: str) -> bool:
        """
        :return: Whether the given event is dynamically generated.
        """

        default_event_types = [e.value for e in EventTypes]
        return event and event not in default_event_types

    @classmethod
    def get_event_uid(cls, event: str) -> Optional[str]:
        """
        :return: The uid of the column or menu item that starts the given event, or
            None if the element itself does.
        """

        return event.split("_", 1)[0] if cls.is_dynamic_event(event) else None

    @staticmethod
    def get_type_registry() -> ModelRegistryMixin:
        from jadawel.contrib.builder.workflow_actions.registries import (
            builder_workflow_action_type_registry,
        )

        return builder_workflow_action_type_registry

    def get_parent(self):
        return self.page

    @classmethod
    def get_last_order_element_scope(cls, element: Element):
        # The trashed ones are included so that they are restored at their own place.
        queryset = BuilderWorkflowAction.objects_and_trash.filter(element=element)
        return cls.get_highest_order_of_queryset(queryset) + 1

    @classmethod
    def get_last_order_page_scope(cls, page: Page):
        queryset = BuilderWorkflowAction.objects_and_trash.filter(
            page=page, element=None
        )
        return cls.get_highest_order_of_queryset(queryset) + 1

    class Meta:
        ordering = ("order", "id")


class NotificationWorkflowAction(BuilderWorkflowAction):
    title = FormulaField(default="")
    description = FormulaField(default="")


class OpenPageWorkflowAction(BuilderWorkflowAction, NavigationElementMixin):
    pass


class LogoutWorkflowAction(BuilderWorkflowAction):
    pass


class RefreshDataSourceWorkflowAction(BuilderWorkflowAction):
    data_source = models.ForeignKey(
        "builder.DataSource",
        null=True,
        on_delete=models.SET_NULL,
        help_text="The data source we want to refresh for this action.",
    )


class BuilderWorkflowServiceAction(BuilderWorkflowAction):
    service = models.ForeignKey(
        Service,
        help_text="The service which this action is associated with.",
        on_delete=models.CASCADE,
    )

    class Meta:
        abstract = True


class LocalJadawelCreateRowWorkflowAction(BuilderWorkflowServiceAction): ...


class LocalJadawelUpdateRowWorkflowAction(BuilderWorkflowServiceAction): ...


class LocalJadawelDeleteRowWorkflowAction(BuilderWorkflowServiceAction): ...


class CoreHTTPRequestWorkflowAction(BuilderWorkflowServiceAction): ...


class CoreSMTPEmailWorkflowAction(BuilderWorkflowServiceAction): ...


class AIAgentWorkflowAction(BuilderWorkflowServiceAction): ...


class SlackWriteMessageWorkflowAction(BuilderWorkflowServiceAction): ...
