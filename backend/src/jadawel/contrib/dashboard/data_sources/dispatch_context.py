from datetime import tzinfo
from typing import TYPE_CHECKING, Any, Dict, Optional

from django.http import HttpRequest

from jadawel.core.services.dispatch_context import DispatchContext

if TYPE_CHECKING:
    from jadawel.contrib.dashboard.widgets.models import Widget


class DashboardDispatchContext(DispatchContext):
    own_properties = [
        "widget",
        "viewer_filters",
        "viewer_timezone",
    ]

    def __init__(
        self,
        request: HttpRequest,
        widget: Optional["Widget"] = None,
        viewer_filters: Optional[Dict[int, Any]] = None,
        viewer_timezone: Optional[tzinfo] = None,
    ):
        self.request = request
        self.widget = widget
        self.viewer_filters = viewer_filters or {}
        self.viewer_timezone = viewer_timezone

        super().__init__()

    def range(self, service):
        offset, count = 0, None
        return [offset, count]

    def is_publicly_searchable(self):
        return False

    def search_query(self):
        return None

    def searchable_fields(self):
        return []

    def is_publicly_filterable(self):
        return False

    def filters(self):
        return None

    def is_publicly_sortable(self):
        return False

    def sortings(self):
        return None

    def public_allowed_properties(self):
        return None

    def validate_filter_search_sort_fields(self): ...

    def narrow_queryset(self, service, model, queryset):
        """
        Jadawel fork: applies the values the viewer picked in the dashboard's filters.
        """

        if not self.viewer_filters:
            return queryset

        from arabase.dashboard.filters.links import narrow_queryset

        return narrow_queryset(
            service,
            model,
            queryset,
            self.viewer_filters,
            self.viewer_timezone,
            self.viewer,
        )

    @property
    def viewer(self):
        """The user looking at the dashboard, who may see less than its data source."""

        return getattr(self.request, "user", None)
