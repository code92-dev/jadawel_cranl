from django.conf import settings
from django.db import models

from jadawel.contrib.automation.history.constants import HistoryStatusChoices


class AutomationHistory(models.Model):
    started_on = models.DateTimeField()
    completed_on = models.DateTimeField(null=True, blank=True)

    message = models.TextField()
    message_details = models.JSONField(
        db_default=None,
        null=True,
        blank=True,
        help_text="The code of the message and the values in it, so that a client can "
        "translate it. Empty for a message without a code.",
    )

    status = models.CharField(
        choices=HistoryStatusChoices.choices,
        max_length=16,
    )

    class Meta:
        abstract = True
        ordering = ("-started_on", "id")


class AutomationWorkflowHistory(AutomationHistory):
    original_workflow = models.ForeignKey(
        "automation.AutomationWorkflow",
        on_delete=models.CASCADE,
        related_name="workflow_histories",
        # TODO ZDM: Make non-nullable after next release and add backfill
        # migration. See: https://github.com/baserow/baserow/issues/5236
        null=True,
    )
    workflow = models.ForeignKey(
        "automation.AutomationWorkflow",
        on_delete=models.CASCADE,
        related_name="cloned_workflow_histories",
    )
    simulate_until_node = models.ForeignKey(
        "automation.AutomationNode",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="simulation_histories",
    )

    is_test_run = models.BooleanField(
        db_default=False,
        help_text="True when the workflow is being simulated.",
    )

    event_payload = models.JSONField(
        db_default=None,
        null=True,
        blank=True,
        help_text="Event payload received by the workflow.",
    )

    cancellation_requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        db_default=None,
        help_text="The user who requested the cancellation of this run.",
    )
    cancellation_requested_on = models.DateTimeField(
        null=True,
        blank=True,
        db_default=None,
        help_text="When the cancellation of this run was requested.",
    )

    halted = models.BooleanField(
        default=False,
        db_default=False,
        help_text="True when no node of this run may be dispatched anymore, e.g. "
        "because it exceeded one of its limits. A run that failed isn't always "
        "halted: the next iterations of a loop still run.",
    )

    jump_count = models.PositiveIntegerField(
        default=0,
        db_default=0,
        help_text='How often a "Go back to a step" step of this run went back to an earlier step.',
    )

    chain_depth = models.PositiveIntegerField(
        default=0,
        db_default=0,
        help_text="How many runs, one started by the other, came before this run.",
    )

    class Meta(AutomationHistory.Meta):
        indexes = [
            models.Index(
                fields=["workflow", "-started_on"],
                name="wa_hist_started_idx",
            ),
            models.Index(
                fields=["workflow", "status", "-started_on"],
                name="wa_hist_status_started_idx",
            ),
        ]


class AutomationWorkflowHistoryResponse(models.Model):
    workflow_history = models.OneToOneField(
        "automation.AutomationWorkflowHistory",
        on_delete=models.CASCADE,
        related_name="response",
    )
    status_code = models.PositiveSmallIntegerField()
    headers = models.JSONField(db_default={}, default=dict)
    body = models.JSONField(db_default=None, default=None, null=True, blank=True)
    body_type = models.CharField(max_length=10)
    source_node = models.ForeignKey(
        "automation.AutomationNode",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="workflow_history_responses",
    )
    is_default = models.BooleanField(
        db_default=False,
        default=False,
    )


class AutomationNodeHistory(AutomationHistory):
    workflow_history = models.ForeignKey(
        "automation.AutomationWorkflowHistory",
        on_delete=models.CASCADE,
        related_name="node_histories",
    )
    node = models.ForeignKey(
        "automation.AutomationNode",
        on_delete=models.CASCADE,
        related_name="node_histories",
    )
    attempt = models.PositiveSmallIntegerField(
        default=1,
        db_default=1,
        help_text="Which attempt of the node this entry records, starting at 1.",
    )
    iteration_path = models.CharField(
        default="",
        db_default="",
        help_text="The iterations of the loops the node was dispatched in. The same "
        "as that of its result, but known before there is one.",
    )
    resume_at = models.DateTimeField(
        null=True,
        blank=True,
        db_default=None,
        help_text="When a waiting node goes on, or a failed one is tried again.",
    )
    resume_state = models.JSONField(
        null=True,
        blank=True,
        db_default=None,
        help_text="What is needed to go on with a node that waits or that is tried "
        "again. Empty once a task went on with it.",
    )

    class Meta(AutomationHistory.Meta):
        indexes = [
            models.Index(fields=["workflow_history", "node"]),
            models.Index(
                fields=["resume_at"],
                condition=models.Q(resume_state__isnull=False),
                name="wa_node_hist_waiting_idx",
            ),
        ]


class AutomationNodeResult(models.Model):
    node_history = models.ForeignKey(
        "automation.AutomationNodeHistory",
        on_delete=models.CASCADE,
        related_name="node_results",
    )

    iteration_path = models.CharField(
        db_default="",
        default="",
        help_text="Keeps track of the iteration path that generated the result.",
    )

    result = models.JSONField(
        db_default={},
        help_text="Contains node results.",
    )

    class Meta:
        unique_together = [["node_history", "iteration_path"]]
