from typing import Any, Dict, List, Optional, Set, Union
from uuid import uuid4

from django.db.models import Q
from django.utils.functional import cached_property

from jadawel.contrib.database.fields.exceptions import FilterFieldNotFound
from jadawel.contrib.database.fields.field_filters import (
    FILTER_TYPE_AND,
    FILTER_TYPE_OR,
    AdvancedFilterBuilder,
    AnnotatedQ,
    FilterBuilder,
    GroupedFiltersAdapter,
)
from jadawel.contrib.database.table.models import GeneratedTableModel
from jadawel.contrib.database.views.exceptions import (
    InvalidAPIGroupedFiltersFormatException,
    ViewFilterTypeNotAllowedForField,
)
from jadawel.contrib.database.views.models import ViewFilter

from .models import View
from .registries import view_filter_type_registry


def get_q_from_view_filter(
    view_filter: ViewFilter, table_model: GeneratedTableModel
) -> Union[Q, AnnotatedQ]:
    """
    Returns a Q or an AnnotatedQ object based on the provided view filter.

    :param view_filter: The view filter to convert to a Q object.
    :param table_model: The table model for which the view filter should be
        generated.
    :return: A Q or AnnotatedQ object based on the provided view filter.
    """

    if view_filter.field_id not in table_model._field_objects:
        raise FilterFieldNotFound(
            view_filter.field_id, f"Field {view_filter.field_id} does not exist."
        )

    field_object = table_model._field_objects[view_filter.field_id]
    field_name = field_object["name"]
    field_type = field_object["type"]
    field_instance = field_object["field"]
    model_field = table_model._meta.get_field(field_name)
    view_filter_type = view_filter_type_registry.get(view_filter.type)

    if not view_filter_type.field_is_compatible(field_instance):
        raise ViewFilterTypeNotAllowedForField(view_filter.type, field_type.type)

    return view_filter_type.get_filter(
        field_name, view_filter.value, model_field, field_object["field"]
    )


class ViewGroupedFiltersAdapter(GroupedFiltersAdapter):
    def __init__(self, instance: View, model: GeneratedTableModel, **kwargs):
        super().__init__(instance, model)

    @property
    def filters(self):
        return self.instance.viewfilter_set.all()

    @property
    def groups(self):
        return self.instance.filter_groups.all()

    def get_q_from_filter(self, _filter) -> Union[Q, AnnotatedQ]:
        return get_q_from_view_filter(_filter, self.model)


class HiddenFieldFiltersAdapter(ViewGroupedFiltersAdapter):
    """
    Fork: what is left of the filters of a view when a user replaces those they can see,
    which are the ones on fields that aren't hidden from them. See PATCHES.md.

    A visible filter that is an alternative to a hidden one stays: without it, fewer
    rows would be left than the view itself shows.
    """

    def __init__(
        self, instance: View, model: GeneratedTableModel, hidden_field_ids: Set[int]
    ):
        super().__init__(instance, model)
        self.hidden_field_ids = hidden_field_ids

    @cached_property
    def filters(self):
        filters = list(super().filters)
        groups = {group.id: group for group in self.groups}

        def group_ids(view_filter):
            """The groups the filter is in, up to the view itself, which is None."""

            group_id = view_filter.group_id
            while group_id is not None:
                yield group_id
                group_id = groups[group_id].parent_group_id
            yield None

        alternatives = {
            group_id
            for view_filter in filters
            if view_filter.field_id in self.hidden_field_ids
            for group_id in group_ids(view_filter)
            if (groups[group_id] if group_id else self).filter_type == FILTER_TYPE_OR
        }
        return [
            view_filter
            for view_filter in filters
            if view_filter.field_id in self.hidden_field_ids
            or alternatives.intersection(group_ids(view_filter))
        ]


class APIViewFilter:
    """
    Provides an interface similar to the original `ViewFilter` for the
    AdvancedFilterBuilder. This class is useful for temporary filters that are
    not stored in the db but need the same capabilities of the django model. For
    example, this is used by public views to create filters on the fly.
    """

    def __init__(self, field_id, type, value, group_id, pk=None):
        self.pk = pk or uuid4()
        self.field_id = field_id
        self.type = type
        self.value = value
        self.group_id = group_id

    @property
    def id(self):
        return self.pk


class APIFilterGroup:
    """
    Provides an interface similar to the original `ViewFilterGroup` for the
    AdvancedFilterBuilder. This class is useful for temporary filter groups that
    are not stored in the db but need the same capabilities of the django model.
    For example, this is used by public views to create filters on the fly.
    """

    def __init__(self, filter_type, parent_group_id=None, pk=None):
        self.pk = pk or uuid4()
        self.parent_group_id = parent_group_id
        self.filter_type = filter_type
        if filter_type not in [FILTER_TYPE_AND, FILTER_TYPE_OR]:
            raise ValueError(f"Unknown filter type {filter_type}.")

    @property
    def id(self):
        return self.pk


class APIGroupedFiltersAdapter(GroupedFiltersAdapter):
    """
    This adapter is used to get a list of filters and groups from a serialized
    filter tree. For example, this is used by public views to create filters on
    the fly.
    """

    def __init__(
        self,
        filter_type: str,
        filters: List[APIViewFilter],
        groups: List[APIFilterGroup],
        model: GeneratedTableModel,
        **kwargs,
    ):
        self._filter_type = filter_type
        self.model = model
        self._filters = filters
        self._groups = groups

    @property
    def filter_type(self):
        return self._filter_type

    @property
    def filters(self):
        return self._filters

    @property
    def groups(self):
        return self._groups

    def get_q_from_filter(self, _filter) -> Union[Q, AnnotatedQ]:
        return get_q_from_view_filter(_filter, self.model)

    @staticmethod
    def from_serialized_filter_tree(
        serialized_filter_tree: Dict[str, Any],
        model: GeneratedTableModel,
        only_filter_by_field_ids: Optional[List[int]] = None,
        user_field_names: Optional[bool] = False,
    ) -> "APIGroupedFiltersAdapter":
        """
        Create a PublicViewGroupedFiltersAdapter from a serialized
        tree of filters. The format of the serialized filter tree is:
        {
          "filter_type": "AND",
          "filters": [{"field": 1, "type": "contains", "value": "a"}],
          "groups": [{
            "filter_type": "OR",
            "filters": [
                {"field": 1, "type": "contains", "value": "b"},
                {"field": 1, "type": "contains", "value": "c"}
            ],
            "groups": [],
          }],
        }
        So we need to extract and create a flat list of all the filters and the groups
        in the correct order to make the adapter work with the AdvancedFilterBuilder.

        :param serialized_filter_tree: The serialized filter tree.
        :param model: The model for which the filters are created.
        :param only_filter_by_field_ids: If provided, only allow filters for the
            provided field ids.
        :param user_field_names: If True, the field names in the serialized filter
            tree are user field names instead of field ids.
        :return: A PublicViewGroupedFiltersAdapter.
        :raises InvalidAPIGroupedFiltersFormatException: If the serialized filter
            tree is not in the correct format.
        """

        filters = []
        groups = []

        def extract_filters_and_groups(
            filter_tree: Dict[str, Any], parent_group_id: Optional[int] = None
        ):
            """
            Extract filters and groups from the nested filter tree in order to
            create an adapter compatible with the AdvancedFilterBuilder.
            """

            user_field_name_to_id_mapping = (
                {v["field"].name: k for k, v in model._field_objects.items()}
                if user_field_names
                else {}
            )

            for filter in filter_tree.get("filters", []):
                if user_field_names:
                    field_id = user_field_name_to_id_mapping.get(filter["field"], None)
                else:
                    field_id = filter["field"]

                if (
                    only_filter_by_field_ids is not None
                    and field_id not in only_filter_by_field_ids
                ):
                    raise FilterFieldNotFound(
                        field_id, f"Field {field_id} does not exist."
                    )
                temp_filter = APIViewFilter(
                    field_id=field_id,
                    type=filter["type"],
                    value=filter["value"],
                    group_id=parent_group_id,
                )
                filters.append(temp_filter)

            for group in filter_tree.get("groups", []):
                temp_group = APIFilterGroup(
                    filter_type=group["filter_type"],
                    parent_group_id=parent_group_id,
                )
                groups.append(temp_group)
                extract_filters_and_groups(group, parent_group_id=temp_group.id)

        try:
            root_node = APIFilterGroup(
                filter_type=serialized_filter_tree["filter_type"]
            )
            extract_filters_and_groups(serialized_filter_tree)

        except (KeyError, AttributeError, ValueError, TypeError):
            raise InvalidAPIGroupedFiltersFormatException()

        return APIGroupedFiltersAdapter(
            filter_type=root_node.filter_type,
            filters=filters,
            groups=groups,
            model=model,
        )


def construct_filter_builder_from_grouped_api_filters(
    api_filters: Dict[str, Any],
    model: GeneratedTableModel,
    only_filter_by_field_ids: Optional[List[int]] = None,
    user_field_names: Optional[bool] = False,
) -> FilterBuilder:
    """
    Construct a filter builder from a validated filter tree.

    :param api_filters: The validated filter tree.
    :param model: The model for which the filters are created.
    :param only_filter_by_field_ids: If provided, only allow filters for the
        provided field ids.
    :param user_field_names: If True, the field names in the serialized filter
        tree are user field names instead of field ids.
    :return: A FilterBuilder.
    """

    adapter = APIGroupedFiltersAdapter.from_serialized_filter_tree(
        api_filters,
        model,
        only_filter_by_field_ids=only_filter_by_field_ids,
        user_field_names=user_field_names,
    )
    return AdvancedFilterBuilder(adapter).construct_filter_builder()
