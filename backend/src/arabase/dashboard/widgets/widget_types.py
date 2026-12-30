from typing import Any

from rest_framework import serializers

from arabase.dashboard.filters.links import MAX_LINKS, validate_links
from arabase.dashboard.filters.types import (
    FILTER_TYPE_CHOICE,
    OPERATORS_BY_TYPE,
)
from arabase.dashboard.widgets.base import (
    DataSourceBackedWidgetType,
    DisplayedFieldsWidgetTypeMixin,
)
from arabase.dashboard.widgets.models import (
    ChartWidget,
    FilterWidget,
    ProgressWidget,
    RecordsListWidget,
    TextWidget,
    UpcomingDatesWidget,
)
from arabase.integrations.local_jadawel.models import remap_series_key
from arabase.integrations.local_jadawel.service_types import (
    LocalJadawelGroupedAggregateRowsUserServiceType,
)
from arabase.integrations.local_jadawel.upcoming_rows import (
    LocalJadawelUpcomingRowsUserServiceType,
)
from jadawel.contrib.dashboard.widgets.registries import WidgetType
from jadawel.contrib.integrations.local_jadawel.service_types import (
    LocalJadawelAggregateRowsUserServiceType,
    LocalJadawelListRowsUserServiceType,
)


class ChartWidgetType(DataSourceBackedWidgetType):
    """
    The type name matches upstream Jadawel's premium chart widget so that
    dashboards and templates that contain charts import into this fork.
    """

    type = "chart"
    model_class = ChartWidget
    service_type_name = LocalJadawelGroupedAggregateRowsUserServiceType.type
    allowed_fields = WidgetType.allowed_fields + [
        "chart_type",
        "series_config",
        "show_legend",
    ]
    serializer_field_names = [
        "data_source_id",
        "chart_type",
        "series_config",
        "show_legend",
    ]
    request_serializer_field_names = ["chart_type", "series_config", "show_legend"]

    class SerializedDict(DataSourceBackedWidgetType.SerializedDict):
        chart_type: str
        series_config: dict
        show_legend: bool

    def deserialize_property(
        self,
        prop_name: str,
        value: Any,
        id_mapping: dict[str, Any],
        **kwargs,
    ) -> Any:
        if prop_name == "series_config" and value:
            return self._remap_series_config(value, id_mapping)

        return super().deserialize_property(prop_name, value, id_mapping, **kwargs)

    @staticmethod
    def _remap_series_config(series_config: dict, id_mapping: dict[str, Any]) -> dict:
        """
        `series_config` is keyed by `field_<id>_<aggregation type>`, so the field
        ids inside those keys have to be remapped or every override would be
        orphaned after an import.
        """

        field_mapping = id_mapping.get("database_fields", {})
        return {
            remap_series_key(key, field_mapping): config
            for key, config in series_config.items()
        }


class RecordsListWidgetType(DisplayedFieldsWidgetTypeMixin, DataSourceBackedWidgetType):
    """The latest rows of a table or view."""

    type = "records_list"
    model_class = RecordsListWidget
    service_type_name = LocalJadawelListRowsUserServiceType.type
    allowed_fields = WidgetType.allowed_fields + ["field_ids"]
    serializer_field_names = ["data_source_id", "field_ids"]
    request_serializer_field_names = ["field_ids"]
    field_ids_help_text = (
        "Ids of the fields to show, in order. An empty list lets the widget choose."
    )

    class SerializedDict(DataSourceBackedWidgetType.SerializedDict):
        field_ids: list


class ProgressWidgetType(DataSourceBackedWidgetType):
    """An aggregation measured against a target."""

    type = "progress"
    model_class = ProgressWidget
    service_type_name = LocalJadawelAggregateRowsUserServiceType.type
    allowed_fields = WidgetType.allowed_fields + [
        "target_value",
        "display_style",
        "warning_threshold",
        "success_threshold",
    ]
    serializer_field_names = [
        "data_source_id",
        "target_value",
        "display_style",
        "warning_threshold",
        "success_threshold",
    ]
    request_serializer_field_names = [
        "target_value",
        "display_style",
        "warning_threshold",
        "success_threshold",
    ]

    class SerializedDict(DataSourceBackedWidgetType.SerializedDict):
        target_value: str
        display_style: str
        warning_threshold: int
        success_threshold: int

    def prepare_value_for_db(self, values: dict, instance=None):
        values = super().prepare_value_for_db(values, instance)

        # A target of zero would make every percentage a division by zero, and a
        # negative one has no meaning as a goal.
        target = values.get("target_value", None)
        if target is not None and target <= 0:
            raise serializers.ValidationError(
                {"target_value": "The target value must be greater than zero."}
            )

        # Thresholds that cross over would colour the widget by whichever check
        # happened to run first.
        warning = values.get(
            "warning_threshold", getattr(instance, "warning_threshold", None)
        )
        success = values.get(
            "success_threshold", getattr(instance, "success_threshold", None)
        )
        if warning is not None and success is not None and warning > success:
            raise serializers.ValidationError(
                {
                    "warning_threshold": "The warning threshold cannot be above "
                    "the success threshold."
                }
            )

        return values


class UpcomingDatesWidgetType(
    DisplayedFieldsWidgetTypeMixin, DataSourceBackedWidgetType
):
    """An agenda of rows falling due soon."""

    type = "upcoming_dates"
    model_class = UpcomingDatesWidget
    service_type_name = LocalJadawelUpcomingRowsUserServiceType.type
    # The date column takes a column of its own, so the fallback leaves room
    # for it. Mirrors the `2` the widget component passes.
    default_displayed_field_count = 2
    allowed_fields = WidgetType.allowed_fields + ["field_ids"]
    serializer_field_names = ["data_source_id", "field_ids"]
    request_serializer_field_names = ["field_ids"]
    field_ids_help_text = "Ids of the fields to show alongside the date, in order."

    class SerializedDict(DataSourceBackedWidgetType.SerializedDict):
        field_ids: list


class TextWidgetType(WidgetType):
    """A heading, note or callout; it owns no data source."""

    type = "text"
    model_class = TextWidget
    allowed_fields = WidgetType.allowed_fields + ["body", "text_style"]
    serializer_field_names = ["body", "text_style"]
    request_serializer_field_names = ["body", "text_style"]

    class SerializedDict(WidgetType.SerializedDict):
        body: str
        text_style: str


class FilterTargetSerializer(serializers.Serializer):
    widget_id = serializers.IntegerField(
        help_text="A widget of this dashboard that shows data."
    )
    field_id = serializers.IntegerField(
        help_text="The field of that widget's table the filter reads."
    )


class LinkStateField(serializers.DictField):
    """What a filter does for the viewer in the serializer's context. Without one, such
    as in a real-time message to everybody, for whoever may see every field."""

    def __init__(self, **kwargs):
        super().__init__(**{"source": "*", "read_only": True, **kwargs})

    def to_representation(self, widget):
        return widget.get_link_state(self.context.get("viewer"))


class FilterWidgetType(WidgetType):
    """
    A control that narrows what other widgets show. See `arabase.dashboard.filters`.
    """

    type = "filter"
    model_class = FilterWidget
    allowed_fields = WidgetType.allowed_fields + [
        "filter_type",
        "operator",
        "targets",
        "date_format",
    ]
    serializer_field_names = [
        "filter_type",
        "operator",
        "targets",
        "date_format",
        "link_state",
    ]
    request_serializer_field_names = [
        "filter_type",
        "operator",
        "targets",
        "date_format",
    ]
    serializer_field_overrides = {
        "link_state": LinkStateField(
            help_text="What the filter does now for the viewer: `widget_ids` it "
            "changes, `unavailable_widget_ids` it is linked to but cannot change, and "
            "the `options` a choice offers.",
        )
    }
    request_serializer_field_overrides = {
        "targets": FilterTargetSerializer(many=True, required=False)
    }

    class SerializedDict(WidgetType.SerializedDict):
        filter_type: str
        operator: str
        targets: list
        date_format: str

    def get_field_names(self, request_serializer, extra_params=None, **kwargs):
        field_names = super().get_field_names(
            request_serializer, extra_params, **kwargs
        )
        if (extra_params or {}).get("public", False):
            # A visitor needs to know which widgets a filter changes, not which
            # fields of the tables behind them it reads.
            return [name for name in field_names if name != "targets"]
        return field_names

    def prepare_values(self, values, user, dashboard, instance=None):
        values = super().prepare_values(values, user, dashboard, instance)
        if instance is not None and not values.keys() & {
            "filter_type",
            "operator",
            "targets",
        }:
            return values

        current_type = getattr(instance, "filter_type", None)
        filter_type = values.get("filter_type", current_type) or FILTER_TYPE_CHOICE
        values["filter_type"] = filter_type

        operators = OPERATORS_BY_TYPE[filter_type]
        if "operator" in values:
            if values["operator"] not in operators:
                raise serializers.ValidationError(
                    {
                        "operator": f"A {filter_type} filter compares with one of: "
                        f"{', '.join(operators)}."
                    }
                )
        elif getattr(instance, "operator", None) not in operators:
            values["operator"] = operators[0]

        if "targets" in values:
            values["targets"] = validate_links(
                user,
                dashboard,
                filter_type,
                values["targets"],
                getattr(instance, "targets", None),
            )
        elif current_type is not None and current_type != filter_type:
            # The fields linked so far are of the previous type.
            values["targets"] = []
        return values

    def deserialize_property(
        self,
        prop_name: str,
        value: Any,
        id_mapping: dict[str, Any],
        **kwargs,
    ) -> Any:
        if prop_name == "targets":
            # A dashboard that is copied on its own keeps reading the same tables, so
            # without a mapping the field stays what it is. The widgets are mapped in
            # `after_widgets_imported`: the ones listed later don't exist yet.
            field_mapping = id_mapping.get("database_fields")
            return [
                {
                    "widget_id": target["widget_id"],
                    "field_id": target["field_id"]
                    if field_mapping is None
                    else field_mapping[target["field_id"]],
                }
                for target in (value or [])[:MAX_LINKS]
                if field_mapping is None or target["field_id"] in field_mapping
            ]

        return super().deserialize_property(prop_name, value, id_mapping, **kwargs)

    def after_widgets_imported(self, widget: FilterWidget, id_mapping):
        widget_mapping = id_mapping.get(self.id_mapping_name, {})
        widget.targets = [
            {**target, "widget_id": widget_mapping[target["widget_id"]]}
            for target in widget.targets
            if target["widget_id"] in widget_mapping
        ]
        widget.save(update_fields=["targets"])
