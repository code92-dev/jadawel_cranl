from django.dispatch import Signal

automation_workflow_created = Signal()
automation_workflow_deleted = Signal()
automation_workflow_updated = Signal()
automation_workflow_loaded = Signal()
automation_workflow_published = Signal()
automation_workflows_reordered = Signal()
automation_workflow_dispatch_started = Signal()
automation_workflow_dispatch_cancellation_requested = Signal()
automation_workflow_dispatch_done = Signal()
# Something changed in the history of a run that isn't done yet, e.g. a node waits.
automation_workflow_dispatch_updated = Signal()
