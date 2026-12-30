from abc import ABC
from typing import List

from jadawel.contrib.automation.automation_dispatch_context import (
    AutomationDispatchContext,
)
from jadawel.contrib.automation.history.exceptions import (
    AutomationWorkflowHistoryNodeResultDoesNotExist,
)
from jadawel.contrib.automation.nodes.exceptions import AutomationNodeDoesNotExist
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.core.formula.exceptions import InvalidFormulaContext
from jadawel.core.formula.registries import DataProviderType
from jadawel.core.utils import get_value_at_path

SENTINEL = "__no_results__"


class AutomationDataProviderType(DataProviderType, ABC):
    def get_value_in_node_result(self, node, node_result, path):
        """
        Returns the value at the given path in the result of the given node.

        :param node: The node that produced the result.
        :param node_result: The result as it's stored in the history.
        :param path: The path relative to the node.
        :return: The value at that path.
        """

        service = node.service.specific

        if service.get_type().returns_list:
            node_result = node_result["results"]
            if len(path) >= 2:
                path = [
                    path[0],
                    *service.get_type().prepare_value_path(service, path[1:]),
                ]
        else:
            path = service.get_type().prepare_value_path(service, path)

        return get_value_at_path(node_result, path)


class PreviousNodeProviderType(AutomationDataProviderType):
    type = "previous_node"

    def get_data_chunk(
        self, dispatch_context: AutomationDispatchContext, path: List[str]
    ):
        previous_node_id, *rest = path

        previous_node_id = int(previous_node_id)

        try:
            previous_node = AutomationNodeHandler().get_node(previous_node_id)
        except AutomationNodeDoesNotExist as exc:
            message = "The previous node doesn't exist"
            raise InvalidFormulaContext(message) from exc

        try:
            previous_node_result = dispatch_context.get_previous_node_result(
                previous_node
            )
        except AutomationWorkflowHistoryNodeResultDoesNotExist as exc:
            message = (
                "The previous node id is not present in the dispatch context results"
            )
            raise InvalidFormulaContext(message) from exc

        return self.get_value_in_node_result(previous_node, previous_node_result, rest)

    def import_path(self, path, id_mapping, **kwargs):
        """
        Update the previous node ID of the path.

        :param path: the path part list.
        :param id_mapping: The id_mapping of the process import.
        :return: The updated path.
        """

        previous_node_id, *rest = path

        try:
            new_node_id = id_mapping["automation_workflow_nodes"][int(previous_node_id)]
            node = AutomationNodeHandler().get_node(new_node_id)
        except (KeyError, AutomationNodeDoesNotExist):
            # In the event the `previous_node_id` is not found in the `id_mapping`,
            # or if the previous node does not exist, we return the malformed path.
            return [str(previous_node_id), *rest]
        else:
            service_type = node.service.get_type()
            rest = service_type.import_context_path(rest, id_mapping)

            return [str(new_node_id), *rest]


class CurrentIterationDataProviderType(AutomationDataProviderType):
    type = "current_iteration"

    def get_data_chunk(
        self, dispatch_context: AutomationDispatchContext, path: List[str]
    ):
        parent_node_id, *rest = path

        parent_node_id = int(parent_node_id)
        try:
            parent_node = AutomationNodeHandler().get_node(parent_node_id)
        except AutomationNodeDoesNotExist as exc:
            message = "The parent node doesn't exist"
            raise InvalidFormulaContext(message) from exc

        try:
            parent_node_result = dispatch_context.get_previous_node_result(parent_node)
        except KeyError as exc:
            message = (
                "The parent node id is not present in the dispatch context results"
            )
            raise InvalidFormulaContext(message) from exc

        try:
            current_iteration = dispatch_context.current_iterations[parent_node_id]
        except KeyError as exc:
            message = (
                "The current node iteration is not present in the dispatch context"
            )
            raise InvalidFormulaContext(message) from exc

        current_item = parent_node_result["results"][current_iteration]
        data = {"index": current_iteration, "item": current_item}

        return get_value_at_path(data, rest)

    def import_path(self, path, id_mapping, **kwargs):
        """
        Update the parent node ID of the path.

        :param path: the path part list.
        :param id_mapping: The id_mapping of the process import.
        :return: The updated path.
        """

        parent_node_id, *rest = path

        try:
            new_node_id = id_mapping["automation_workflow_nodes"][int(parent_node_id)]
            node = AutomationNodeHandler().get_node(new_node_id)
        except (KeyError, AutomationNodeDoesNotExist):
            # In the event the `previous_node_id` is not found in the `id_mapping`,
            # or if the previous node does not exist, we return the malformed path.
            return [str(parent_node_id), *rest]
        else:
            service_type = node.service.get_type()
            rest = service_type.import_context_path(rest, id_mapping)

            return [str(new_node_id), *rest]


class CurrentNodeDataProviderType(AutomationDataProviderType):
    """
    The result the node itself just returned. It's only available in the retry
    condition of that node: the node has no result yet in all its other formulas.
    """

    type = "current_node"

    def get_data_chunk(
        self, dispatch_context: AutomationDispatchContext, path: List[str]
    ):
        node = dispatch_context.current_node
        result = dispatch_context.current_node_result

        if node is None or result is None:
            raise InvalidFormulaContext(
                "The result of the current node is only available in its retry condition"
            )

        return self.get_value_in_node_result(node, result, path)

    def import_path(self, path, id_mapping, **kwargs):
        """
        Update the service specific part of the path, like a field ID. The path has
        no node ID, so the node is given by `AutomationNodeHandler.import_nodes`.

        :param path: the path part list.
        :param id_mapping: The id_mapping of the process import.
        :return: The updated path.
        """

        node = kwargs.get("current_node")
        if node is None:
            return path

        return node.service.get_type().import_context_path(path, id_mapping)
