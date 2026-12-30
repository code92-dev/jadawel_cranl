from typing import Any, Dict, List, Optional

from django.contrib.auth.models import AbstractUser

from rest_framework.exceptions import PermissionDenied

from jadawel.contrib.automation.automation_dispatch_context import (
    AutomationDispatchContext,
)
from jadawel.contrib.automation.nodes.constants import (
    AUTOMATION_NODE_DEFAULT_RETRIES,
    AUTOMATION_NODE_MAX_RETRIES,
    AUTOMATION_NODE_MIN_RETRIES,
    ERROR_POLICY_FIELDS,
    AutomationNodeOnFailure,
)
from jadawel.contrib.automation.nodes.exceptions import AutomationNodeNotReplaceable
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.nodes.types import AutomationNodeDict, NodePositionType
from jadawel.contrib.automation.workflows.models import AutomationWorkflow
from jadawel.core.integrations.handler import IntegrationHandler
from jadawel.core.models import Workspace
from jadawel.core.registry import (
    CustomFieldsRegistryMixin,
    EasyImportExportMixin,
    Instance,
    InstanceWithFormulaMixin,
    ModelInstanceMixin,
    ModelRegistryMixin,
    PublicCustomFieldsInstanceMixin,
    Registry,
)
from jadawel.core.services.exceptions import (
    ServiceImproperlyConfiguredDispatchException,
)
from jadawel.core.services.handler import ServiceHandler
from jadawel.core.services.registries import ServiceTypeSubClass, service_type_registry
from jadawel.core.services.types import DispatchResult
from jadawel.core.trash.registries import TrashOperationType


class AutomationNodeType(
    PublicCustomFieldsInstanceMixin,
    InstanceWithFormulaMixin,
    EasyImportExportMixin,
    ModelInstanceMixin,
    Instance,
):
    service_type = None
    parent_property_name = "workflow"
    id_mapping_name = "automation_workflow_nodes"

    # Whether this node type is a trigger. Triggers start workflows.
    is_workflow_trigger = False

    # Whether this node type is an action.
    # Actions are executed as part of workflows.
    is_workflow_action = False

    is_container = False

    # Whether the node can be retried when it fails, see `ERROR_POLICY_FIELDS`.
    # Without an error policy those fields are not accepted, exported or used.
    has_error_policy = False
    # Set to False by the types that must not be repeated once they succeeded, because
    # everything they did would be done twice.
    supports_retry_condition = True

    class SerializedDict(AutomationNodeDict): ...

    def is_deactivated(self, workspace: Workspace) -> bool:
        """
        Returns whether this automation node type is deactivated for the workspace.
        """

        return False

    def raise_if_deactivated(self, workspace: Workspace) -> None:
        if self.is_deactivated(workspace):
            raise PermissionDenied("This automation node type is deactivated.")

    @property
    def allowed_fields(self):
        return super().allowed_fields + [
            "label",
            "service",
        ]

    def before_delete(self, node: AutomationNode) -> None:
        """
        A hook called just before a node is deleted. Can be
        overridden by subclasses to implement specific logic.

        :param node: The node instance to about to be deleted.
        """

    def before_replace(self, node: AutomationNode, new_node_type: Instance) -> None:
        """
        A hook called just before a node is replaced. Can be
        overridden by subclasses to implement specific logic.

        :param node: The node instance to about to be replaced.
        :param new_node_type: The new node type that will
            replace the current one.
        """

        if not node.get_type().is_replaceable_with(new_node_type):
            raise AutomationNodeNotReplaceable(
                "Automation nodes can only be updated with a type of the same "
                "category. Triggers cannot be updated with actions, and vice-versa."
            )

    def before_move(
        self,
        node: AutomationNode,
        reference_node: AutomationNode | None,
        position: NodePositionType,
        output: str,
    ):
        """Called before the node is moved."""

    def before_create(
        self,
        workflow: AutomationWorkflow,
        reference_node: AutomationNode | None,
        position: NodePositionType,
        output: str,
    ):
        """
        A hook called just before a node is created. Can be
        overridden by subclasses to implement specific logic.
        """

    def after_create(self, node: AutomationNode) -> None:
        """
        A hook called just after a node is created. Can be
        overridden by subclasses to implement specific logic.

        :param node: The node instance that was just created.
        """

    def after_import(self, node: AutomationNode, id_mapping: Dict[str, Any]) -> None:
        """
        A hook called after all the nodes of an import were created. Can be overridden
        to set a reference to another node.

        :param node: The node that was imported.
        :param id_mapping: The new id for each old id, per data type.
        """

    def get_service_type(self) -> Optional[ServiceTypeSubClass]:
        return (
            service_type_registry.get(self.service_type) if self.service_type else None
        )

    def is_replaceable_with(self, other_node_type: "AutomationNodeType") -> bool:
        """
        Determines if this node type can be replaced with another node type.

        :param other_node_type: The other node type to check against.
        :return: True if this node type can be replaced with the other, False otherwise.
        """

        return (
            self.is_workflow_trigger == other_node_type.is_workflow_trigger
            and self.is_workflow_action == other_node_type.is_workflow_action
        )

    def export_prepared_values(self, node: AutomationNode) -> Dict[Any, Any]:
        """
        Return a serializable dict of prepared values for the node attributes.

        It is called by undo/redo ActionHandler to store the values in a way that
        could be restored later.

        :param node: The node instance to export values for.
        :return: A dict of prepared values.
        """

        values = {key: getattr(node, key) for key in self.allowed_fields}
        values["service"] = service_type_registry.get(
            self.service_type
        ).export_prepared_values(node.service.specific)
        values["workflow"] = node.workflow_id
        return values

    @property
    def error_policy_fields(self) -> List[str]:
        """The fields of `ERROR_POLICY_FIELDS` that nodes of this type have."""

        if not self.has_error_policy:
            return []
        if self.supports_retry_condition:
            return ERROR_POLICY_FIELDS
        return [field for field in ERROR_POLICY_FIELDS if field != "retry_condition"]

    def get_property_names(self):
        """
        Leaves the error policy out of the export of the nodes that don't have one, and
        ignores it when such a node is imported.
        """

        return [
            name
            for name in super().get_property_names()
            if name not in ERROR_POLICY_FIELDS or name in self.error_policy_fields
        ]

    def export_serialized(self, instance, import_export_config=None, **kwargs):
        """
        `serialize_property` doesn't know the export configuration, so the sensitive
        data of the service, like the webhook uid of a trigger, is removed here.
        """

        serialized = super().export_serialized(
            instance, import_export_config=import_export_config, **kwargs
        )
        if serialized.get("service") and getattr(
            import_export_config, "exclude_sensitive_data", False
        ):
            self.get_service_type().remove_sensitive_data(serialized["service"])
        return serialized

    def serialize_property(
        self,
        node: AutomationNode,
        prop_name: str,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        if prop_name == "service":
            service = node.service.specific
            return service.get_type().export_serialized(
                service, files_zip=files_zip, storage=storage, cache=cache
            )

        return super().serialize_property(
            node,
            prop_name,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
        )

    def deserialize_property(
        self,
        prop_name: str,
        value: Any,
        id_mapping: Dict[str, Any],
        files_zip=None,
        storage=None,
        cache=None,
        **kwargs,
    ) -> Any:
        """
        Responsible for deserializing a property of the node type.

        :param prop_name: the name of the property being transformed.
        :param value: the value of this property.
        :param id_mapping: the id mapping dict.
        :return: the deserialized version for this property.
        """

        if prop_name == "on_failure":
            is_known = value in AutomationNodeOnFailure.values
            return value if is_known else AutomationNodeOnFailure.STOP

        if prop_name == "max_retries":
            if not isinstance(value, int):
                return AUTOMATION_NODE_DEFAULT_RETRIES
            return min(
                max(value, AUTOMATION_NODE_MIN_RETRIES), AUTOMATION_NODE_MAX_RETRIES
            )

        if prop_name == "service" and value:
            serialized_service = value
            integration = IntegrationHandler().get_imported_integration(
                serialized_service.get("integration_id", None), id_mapping
            )

            return ServiceHandler().import_service(
                integration,
                serialized_service,
                id_mapping,
                storage=storage,
                cache=cache,
                files_zip=files_zip,
                # We don't migrate formulas here but later after the node import
                import_export_config=kwargs.get("import_export_config"),
            )
        return super().deserialize_property(
            prop_name,
            value,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
            **kwargs,
        )

    def import_serialized(
        self,
        parent: Any,
        serialized_values: Dict[str, Any],
        id_mapping: Dict[str, Dict[str, Any]],
        **kwargs,
    ):
        if "automation_edge_outputs" not in id_mapping:
            id_mapping["automation_edge_outputs"] = {}

        return super().import_serialized(
            parent,
            serialized_values,
            id_mapping,
            **kwargs,
        )

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: AutomationNode = None,
    ) -> Dict[str, Any]:
        """
        Responsible for preparing the node's service. By default,
        the only step is to pass any `service` data into the service.

        :param values: The full node values to prepare.
        :param user: The user on whose behalf the change is made.
        :param instance: A `AutomationNode` instance.
        :return: The modified node values, prepared.
        """

        from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler

        service_type = service_type_registry.get(self.service_type)

        if not instance:
            # If we haven't received a node instance, we're preparing
            # as part of creating a new node. If this happens, we need
            # to create a new service.
            service = ServiceHandler().create_service(service_type)

        else:
            service = instance.service.specific

        # If we received any service values, prepare them.
        service_values = values.pop("service", None) or {}
        prepared_service_values = service_type.prepare_values(
            service_values, user, service if instance else None
        )

        # Update the service instance with any prepared service values.
        ServiceHandler().update_service(
            service_type, service, **prepared_service_values
        )

        values["service"] = service

        if (reference_node_id := values.get("reference_node_id", None)) is not None:
            values["reference_node"] = AutomationNodeHandler().get_node(
                reference_node_id
            )

        return values

    def get_pytest_params(self, pytest_data_fixture) -> Dict[str, Any]: ...

    def dispatch(
        self,
        automation_node: AutomationNode,
        dispatch_context: AutomationDispatchContext,
    ) -> DispatchResult:
        if self.is_deactivated(
            automation_node.workflow.get_original().automation.workspace
        ):
            raise ServiceImproperlyConfiguredDispatchException(
                "This node type is not available for this workspace."
            )

        return ServiceHandler().dispatch_service(
            automation_node.service.specific, dispatch_context
        )

    def resume_dispatch(
        self,
        automation_node: AutomationNode,
        state: Dict[str, Any],
        dispatch_context: AutomationDispatchContext,
    ) -> DispatchResult:
        """
        Finishes the dispatch of a node that had to wait.

        :param automation_node: The node that was waiting.
        :param state: The state its service stored when it was dispatched.
        :param dispatch_context: The context to go on with.
        """

        service = automation_node.service.specific
        return service.get_type().resume_dispatch(service, state, dispatch_context)


class AutomationNodeTypeRegistry(
    Registry,
    ModelRegistryMixin,
    CustomFieldsRegistryMixin,
):
    """Contains all registered automation node types."""

    name = "automation_node_type"


class ReplaceAutomationNodeTrashOperationType(TrashOperationType):
    """
    The replace-automation-node trash operation is used when an automation node is
    replaced with another node type. This operation type exists to ensure that extra
    steps are followed when the node is restored from its trashed state.
    """

    type = "replace_automation_node"

    """
    This trash operation type is 'managed'. We don't want users to interact with
    it in the workspace trash, the system is responsible for it.
    """
    managed = True

    """
    In this trash operation type we don't want to send any created or deleted signals.
    We need to be precise with our realtime signals, so at a strategic time we use
    the `replace` signal instead.
    """
    send_post_restore_created_signal = False
    send_post_trash_deleted_signal = False


automation_node_type_registry = AutomationNodeTypeRegistry()
