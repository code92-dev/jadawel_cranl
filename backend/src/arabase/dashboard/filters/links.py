"""Which widgets a filter changes, and through which field.

A filter stores its links as ``[{"widget_id": 1, "field_id": 2}]``. They are checked
every time they are used, never assumed: a linked field can be trashed, become another
type or be hidden from the dashboard's authorised user, and a linked widget can be
trashed or moved to another table, long after an editor saved the link. A link that no
longer holds does nothing until it does again, so restoring a field from the trash
brings its filters back.
"""

from typing import Any, Dict, Iterable, List, Optional, Set

from django.db.models import QuerySet

from rest_framework.exceptions import ValidationError

from arabase.dashboard.filters.queries import filter_condition
from arabase.dashboard.filters.types import (
    FILTER_TYPE_CHOICE,
    filter_type_for_field,
    is_boolean_field,
)
from arabase.dashboard.filters.values import parse_filter_value
from jadawel.contrib.dashboard.widgets.handler import WidgetHandler
from jadawel.contrib.dashboard.widgets.models import Widget
from jadawel.contrib.database.api.views.utils import get_additional_hidden_field_ids
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.fields.operations import ListFieldsOperationType
from jadawel.core.db import specific_iterator
from jadawel.core.handler import CoreHandler
from jadawel.core.services.handler import ServiceHandler
from jadawel.core.services.models import Service

MAX_LINKS = 50


def get_link_state(filter_widget) -> Dict[str, Any]:
    """
    What a filter does right now, for the interface.

    `widget_ids` are the widgets it changes and `options` the choices it offers: the
    options of the linked fields, merged by name.
    """

    widget_ids, options = [], {}
    for link, field in _get_working_links(filter_widget):
        widget_ids.append(link["widget_id"])
        if filter_widget.filter_type != FILTER_TYPE_CHOICE:
            continue
        if is_boolean_field(field):
            for value in ("true", "false"):
                options.setdefault(value, {"value": value, "boolean": True})
        else:
            for option in field.select_options.all():
                options.setdefault(
                    option.value, {"value": option.value, "color": option.color}
                )
    return {"widget_ids": widget_ids, "options": list(options.values())}


def _get_working_links(filter_widget) -> List[tuple[dict, Any]]:
    targets = filter_widget.targets or []
    if not targets:
        return []

    widgets = {
        widget.id: widget
        for widget in WidgetHandler().get_widgets(
            filter_widget.dashboard,
            base_queryset=Widget.objects.filter(
                id__in=[target["widget_id"] for target in targets]
            ),
        )
        if getattr(widget, "data_source_id", None)
    }
    services = {
        service.dashboard_data_source.id: service
        for service in ServiceHandler().get_services(
            base_queryset=Service.objects.filter(
                dashboard_data_source__in=[
                    widget.data_source_id for widget in widgets.values()
                ]
            )
        )
    }
    fields = {
        field.id: field
        for field in specific_iterator(
            Field.objects.filter(
                id__in=[target["field_id"] for target in targets],
                table__trashed=False,
                table__database__trashed=False,
            ).select_related("table__database"),
            per_content_type_queryset_hook=lambda model, queryset: (
                queryset.prefetch_related("select_options")
            ),
        )
    }

    working = []
    for target in targets:
        widget = widgets.get(target["widget_id"])
        service = services.get(widget.data_source_id) if widget else None
        field = fields.get(target["field_id"])
        if (
            service is not None
            and field is not None
            and field.table_id == getattr(service, "table_id", None)
            and filter_type_for_field(field) == filter_widget.filter_type
            and field.id not in _hidden_field_ids(service, field.table)
        ):
            working.append((target, field))
    return working


def _hidden_field_ids(service, table, viewer=None) -> Set[int]:
    """
    The fields a filter must not read: those hidden from the user the dashboard reads
    its data as, and those hidden from whoever is looking.
    """

    users = [viewer]
    if service.integration_id:
        users.append(getattr(service.integration.specific, "authorized_user", None))
    hidden = set()
    for user in users:
        if user is not None and getattr(user, "is_authenticated", False):
            hidden |= get_additional_hidden_field_ids(user, table)
    return hidden


def narrow_queryset(
    service, model, queryset: QuerySet, values: Dict[int, Any], tzinfo, viewer
) -> QuerySet:
    """
    Applies the viewer's filters that are linked to the widget reading this service.

    Only ever adds conditions, so the widget's own filters and its view's still hold.

    :param values: What the viewer sent, by filter widget id.
    :param viewer: The signed-in viewer, or None for a visitor of a public link.
    :raises InvalidDashboardFilterValue: When a value cannot be read.
    """

    from arabase.dashboard.widgets.models import FilterWidget

    data_source = getattr(service, "dashboard_data_source", None)
    if data_source is None:
        return queryset

    filter_widgets = [
        filter_widget
        for filter_widget in FilterWidget.objects.filter(
            dashboard_id=data_source.dashboard_id, id__in=list(values), trashed=False
        ).order_by("order", "id")
        if filter_widget.targets
    ]
    if not filter_widgets:
        return queryset

    widget_ids = {
        widget.id
        for widget in WidgetHandler().get_widgets(data_source.dashboard)
        if getattr(widget, "data_source_id", None) == data_source.id
    }
    hidden_field_ids = None
    for filter_widget in filter_widgets:
        for target in filter_widget.targets:
            field_object = model._field_objects.get(target["field_id"])
            if target["widget_id"] not in widget_ids or field_object is None:
                continue
            field = field_object["field"]
            if filter_type_for_field(field) != filter_widget.filter_type:
                continue
            if hidden_field_ids is None:
                hidden_field_ids = _hidden_field_ids(service, service.table, viewer)
            if field.id in hidden_field_ids:
                continue

            value = parse_filter_value(
                filter_widget.filter_type,
                filter_widget.operator,
                values[filter_widget.id],
            )
            if value is not None:
                queryset = queryset.filter(
                    filter_condition(
                        model,
                        field,
                        filter_widget.filter_type,
                        filter_widget.operator,
                        value,
                        tzinfo,
                    )
                )
    return queryset


def validate_links(
    user,
    dashboard,
    filter_type: str,
    targets: Iterable[dict],
    current_targets: Optional[Iterable[dict]] = None,
) -> List[dict]:
    """
    Checks the links an editor saves.

    An editor may only link a field they can see themselves. Otherwise they could link
    a hidden one and read its values by filtering, or through the public link. Links
    that were already saved are kept without a check: they may point at something that
    is in the trash now, and editing another link should not lose them.

    :param filter_type: The type the filter has after this save.
    :param current_targets: The links the filter has now.
    :raises ValidationError: When a link is not allowed.
    """

    targets = [
        {"widget_id": target["widget_id"], "field_id": target["field_id"]}
        for target in targets
    ]
    if len(targets) > MAX_LINKS:
        raise ValidationError({"targets": f"At most {MAX_LINKS} widgets."})
    if len({target["widget_id"] for target in targets}) != len(targets):
        raise ValidationError({"targets": "Link one field per widget."})

    for target in targets:
        if target in (current_targets or []):
            continue
        widget = (
            Widget.objects_and_trash.filter(
                id=target["widget_id"], dashboard_id=dashboard.id
            )
            .select_related("content_type")
            .first()
        )
        data_source = getattr(widget and widget.specific, "data_source", None)
        if data_source is None or data_source.service_id is None:
            raise ValidationError(
                {
                    "targets": f"The widget with ID {target['widget_id']} is not on "
                    "this dashboard or shows no data to filter."
                }
            )

        service = data_source.service.specific
        table = getattr(service, "table", None)
        field = (
            Field.objects_and_trash.filter(
                id=target["field_id"], table_id=table.id
            ).first()
            if table is not None
            else None
        )
        if field is not None:
            CoreHandler().check_permissions(
                user,
                ListFieldsOperationType.type,
                workspace=table.database.workspace,
                context=table,
            )
        if field is None or field.id in _hidden_field_ids(service, table, user):
            raise ValidationError(
                {
                    "targets": f"The field with ID {target['field_id']} is not in "
                    "the widget's table."
                }
            )
        if filter_type_for_field(field.specific) != filter_type:
            raise ValidationError(
                {
                    "targets": f"A {filter_type} filter cannot read the field with "
                    f"ID {target['field_id']}."
                }
            )
    return targets
