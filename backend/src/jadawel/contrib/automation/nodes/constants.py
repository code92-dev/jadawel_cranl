from django.db import models


class AutomationNodeOnFailure(models.TextChoices):
    """
    What the runner does when a dispatch of the node fails.
    """

    # The node and the run are marked as errored.
    STOP = "stop"
    # The node is dispatched again, up to `max_retries` times, before it and the
    # run are marked as errored.
    RETRY = "retry"


AUTOMATION_NODE_MIN_RETRIES = 1
AUTOMATION_NODE_MAX_RETRIES = 5
AUTOMATION_NODE_DEFAULT_RETRIES = 2

# Seconds to wait before retry 1, 2, ... `AUTOMATION_NODE_MAX_RETRIES`. All
# retries together take less than two minutes: long enough for a remote server
# to restart, short enough for the run not to look stuck.
AUTOMATION_NODE_RETRY_COUNTDOWNS = (2, 5, 15, 30, 60)

# The node fields that make up its error policy. Only the action nodes that can
# fail for a passing reason accept them.
# The task that goes on with a waiting node comes back at least this often, instead of
# staying in the broker for the whole wait: Redis delivers a message again when it
# isn't acknowledged within the visibility timeout, which is an hour by default.
AUTOMATION_WAITING_NODE_MAX_COUNTDOWN_SECONDS = 600
# A waiting node that is this late lost its task, e.g. because Redis was restarted
# without its data. A new one is made, and again after each interval.
AUTOMATION_WAITING_NODE_OVERDUE_SECONDS = 120
AUTOMATION_WAITING_NODE_REQUEUE_INTERVAL_SECONDS = 900

# The same for a retry. It's longer, because a queue that is only busy delays it too.
AUTOMATION_RETRIED_NODE_OVERDUE_SECONDS = 300

ERROR_POLICY_FIELDS = [
    "on_failure",
    "max_retries",
    "retry_condition",
]
