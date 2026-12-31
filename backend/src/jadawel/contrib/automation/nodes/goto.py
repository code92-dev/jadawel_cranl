from typing import Any, Dict, List, Optional

from arabase.run_messages import run_message
from jadawel.contrib.automation.nodes.exceptions import (
    AutomationNodeMisconfiguredService,
)
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.workflows.models import AutomationWorkflow


def get_goto_destination(
    workflow: AutomationWorkflow, service_id: int
) -> Optional[AutomationNode]:
    """
    Returns the node of the workflow a "Go to" step goes to.

    :param workflow: The workflow of the "Go to" step.
    :param service_id: The service of the node.
    :return: The node, or None if the workflow has no such node, for example because
        it's in the trash.
    """

    node = AutomationNode.objects.filter(
        workflow_id=workflow.id, service_id=service_id
    ).first()
    return node and workflow.get_graph().get_node(node.id)


def check_goto_destination(
    node: AutomationNode, destination: Optional[AutomationNode]
) -> None:
    """
    A "Go to" step can only go back, to a step it always comes after. Going forward would
    skip steps whose result a later step may need. Going into a loop, or out of it, would
    leave the runner without the right iteration.

    :param node: The "Go to" node.
    :param destination: The node it goes to.
    :raises AutomationNodeMisconfiguredService: If it can't go there.
    """

    if destination is None:
        raise AutomationNodeMisconfiguredService(
            run_message(
                "goto_not_found",
                "The step to go back to does not exist in this workflow, or it was "
                "deleted.",
            )
        )

    if destination.get_type().is_workflow_trigger:
        raise AutomationNodeMisconfiguredService(
            run_message("goto_trigger", "The step to go back to can't be the trigger.")
        )

    previous_ids = [previous.id for previous in node.get_previous_nodes()]
    if (
        destination.id not in previous_ids
        or destination.get_parent_nodes() != node.get_parent_nodes()
    ):
        raise AutomationNodeMisconfiguredService(
            run_message(
                "goto_not_before",
                "The step to go back to must come before this step, on the same path "
                "and in the same loop.",
            )
        )


def import_goto_destination(node: AutomationNode, id_mapping: Dict[str, Any]) -> None:
    """
    Sets the destination of an imported "Go to" node. In a copy of the whole workflow
    that's the copy of the destination, in a copy of only this node it's the same one.
    """

    service = node.service.specific
    pending = id_mapping.get(service.get_type().PENDING_DESTINATIONS, {})
    exported_id = pending.pop(service.id, None)
    if exported_id is None:
        return

    service_id = id_mapping.get("services", {}).get(exported_id)
    if AutomationNode.objects.filter(
        workflow_id=node.workflow_id, service_id=service_id
    ).exists():
        service.destination_service_id = service_id
        service.save(update_fields=["destination_service"])


def replace_goto_destination(
    node: AutomationNode, new_node: AutomationNode
) -> List[AutomationNode]:
    """
    Lets the "Go to" nodes that go to a node go to the one it was replaced with.

    :return: The "Go to" nodes that were changed.
    """

    from jadawel.contrib.integrations.core.models import CoreGotoService

    services = CoreGotoService.objects.filter(destination_service_id=node.service_id)
    service_ids = list(services.values_list("id", flat=True))
    services.update(destination_service_id=new_node.service_id)
    return [
        goto_node.specific
        for goto_node in AutomationNode.objects.filter(service_id__in=service_ids)
    ]
