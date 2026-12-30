from django.urls import re_path

from jadawel.contrib.automation.api.history.views import (
    AutomationNodeHistoriesView,
    AutomationNodeHistoryResultView,
    CancelAutomationWorkflowHistoryView,
)

app_name = "jadawel.contrib.automation.api.history"

urlpatterns = [
    re_path(
        r"workflow_histories/(?P<workflow_history_id>[0-9]+)/node_histories/$",
        AutomationNodeHistoriesView.as_view(),
        name="node_histories",
    ),
    re_path(
        r"node_histories/(?P<node_history_id>[0-9]+)/result/$",
        AutomationNodeHistoryResultView.as_view(),
        name="node_history_result",
    ),
    re_path(
        r"workflow_histories/(?P<workflow_history_id>[0-9]+)/cancel/$",
        CancelAutomationWorkflowHistoryView.as_view(),
        name="cancel_workflow_history",
    ),
]
