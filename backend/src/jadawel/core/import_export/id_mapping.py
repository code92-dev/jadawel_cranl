from typing import Any, Callable, Dict

from jadawel.core.models import Workspace

# The mappings of applications an import may not hold. A reference is only remapped
# when its mapping exists, and kept as is otherwise, so a builder imported without its
# database would keep the ids of the source instance and point at whatever table or
# field has them here, also one of another workspace. Seeding the mappings clears such
# references instead.
#
# The views mapping is created together with the mappings of its children, see
# `ViewType.import_serialized`, so they're seeded together too.
SEEDED_ID_MAPPINGS = (
    "database_tables",
    "database_fields",
    "database_views",
    "database_view_filters",
    "database_view_filter_groups",
    "database_view_sortings",
    "database_view_group_bys",
    "database_view_decorations",
    "automation_workflows",
)


def seed_id_mappings(id_mapping: Dict[str, Any]) -> None:
    """
    Creates the mappings of applications an import may not hold, so references to
    anything that isn't imported are cleared instead of kept as the ids of the source
    instance.

    :param id_mapping: The id mapping of the import, updated in place.
    """

    for key in SEEDED_ID_MAPPINGS:
        id_mapping.setdefault(key, {})


class WorkspaceIdMapping(dict):
    """
    An id mapping that also keeps the id of an object that isn't part of the import,
    but already is in the workspace that is imported into. An application that is
    exported and imported back on its own stays connected to its tables that way.
    """

    def __init__(self, mapping: Dict[int, int], is_in_workspace: Callable[[Any], bool]):
        super().__init__(mapping)
        self._is_in_workspace = is_in_workspace

    def __missing__(self, key):
        if not isinstance(key, int) or not self._is_in_workspace(key):
            raise KeyError(key)
        self[key] = key
        return key

    def __contains__(self, key):
        try:
            self[key]
        except KeyError:
            return False
        return True

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default


def keep_ids_of_workspace(id_mapping: Dict[str, Any], workspace: Workspace) -> None:
    """
    Lets the applications that are imported from now on refer to the tables, fields and
    views that already are in the workspace. Must only be called once the databases are
    imported, because those must not get mixed up with the ones they're a copy of.

    :param id_mapping: The id mapping of the import, updated in place.
    :param workspace: The workspace that is imported into.
    """

    from jadawel.contrib.database.fields.models import Field
    from jadawel.contrib.database.table.models import Table
    from jadawel.contrib.database.views.models import View

    for key, queryset in (
        ("database_tables", Table.objects.filter(database__workspace=workspace)),
        ("database_fields", Field.objects.filter(table__database__workspace=workspace)),
        ("database_views", View.objects.filter(table__database__workspace=workspace)),
    ):
        if not isinstance(id_mapping[key], WorkspaceIdMapping):
            id_mapping[key] = WorkspaceIdMapping(
                id_mapping[key],
                lambda pk, queryset=queryset: queryset.filter(pk=pk).exists(),
            )
