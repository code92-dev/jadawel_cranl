"""Which fields of a granted table a guest must not see.

A table grant is only as tight as the fields inside it. A link row field
carries the primary-field values of rows in the table it points at; a lookup,
rollup, count or formula field can read values out of a table the guest was
never granted. Field listing and row serialization are all-or-nothing on the
table, so core calls this through the ``get_hidden_field_ids`` plugin hook (see
PATCHES.md) and excludes whatever it returns.

A field is hidden when it reads through to a table the guest does not hold,
which means granting the linked table too makes the field appear — the admin
decides how much of the graph a guest sees by choosing the tables. The same goes
for a field that reads a hidden field, in this table or in another granted one.

The link of an edit row field is hidden as well when following it would let the guest do
more than their level does, see `edit_links_out_of_reach`.
"""

from collections import defaultdict
from typing import Any, Iterable, Optional, Set

from arabase.permissions.table_grants import table_grants_for, workspace_roles
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel


def granted_table_ids(user: Any, workspace_id: int) -> Set[int]:
    """The tables `user` was granted, or none when they are not a guest.

    Reads the guest manager's request-scoped role and grant cache, which the
    permission check in front of every field listing and row payload has
    usually filled already.
    """

    role = workspace_roles(workspace_id, [user.id])[user.id]
    if role != WORKSPACE_USER_PERMISSION_GUEST:
        return set()
    return set(table_grants_for(workspace_id, [user.id])[user.id])


def is_guest(user: Any, workspace_id: int) -> bool:
    """Whether the actor is a person with the GUEST role in the workspace."""

    from django.contrib.auth import get_user_model

    # A user of a published application can have the number of a guest.
    return isinstance(user, get_user_model()) and (
        workspace_roles(workspace_id, [user.id])[user.id]
        == WORKSPACE_USER_PERMISSION_GUEST
    )


def guest_level(user: Any, table: Any) -> Optional[str]:
    """What a guest may do in the table, or None when it wasn't granted to them."""

    workspace_id = table.database.workspace_id
    return table_grants_for(workspace_id, [user.id])[user.id].get(table.id)


def is_form_out_of_reach(user: Any, table: Any, form: Any) -> bool:
    """
    Whether a guest could do more with the edit link of a row than without it. The link
    opens the row in the form, where it is read and changed without asking who does so.
    An editor changes rows anyway, but not the fields that are hidden from them.
    """

    if guest_level(user, table) != TableAccessLevel.EDITOR:
        return True
    if form is None:
        return False
    hidden = field_ids_outside_the_grant(user, table)
    return bool(hidden) and (
        form.active_field_options.filter(field_id__in=hidden).exists()
    )


def edit_links_out_of_reach(user: Any, table: Any) -> Set[int]:
    """The edit row fields of the table that a guest must not see."""

    from jadawel.contrib.database.fields.models import FormViewEditRowField

    fields = FormViewEditRowField.objects.filter(table_id=table.id)
    return {
        field.id
        for field in fields.select_related("form_view__table__database")
        if is_form_out_of_reach(user, table, field.form_view)
    }


def hidden_field_ids_for_guest(user: Any, table: Any) -> Set[int]:
    """Everything of `table` a guest must not see. Nothing for anyone else."""

    if not is_guest(user, table.database.workspace_id):
        return set()
    return field_ids_outside_the_grant(user, table) | edit_links_out_of_reach(
        user, table
    )


def field_ids_outside_the_grant(user: Any, table: Any) -> Set[int]:
    """The fields of `table` that read outside the guest's granted tables."""

    if user is None or not getattr(user, "is_authenticated", False):
        return set()

    from jadawel.contrib.database.fields.dependencies.models import FieldDependency
    from jadawel.contrib.database.fields.models import LinkRowField

    granted = granted_table_ids(user, table.database.workspace_id)
    if not granted:
        # Not a guest at all, or a guest of no tables: core decides. Returning
        # an empty set here is what keeps this hook invisible to every normal
        # member.
        return set()

    # All granted tables are looked at, not only this one: a field can read a field of
    # another granted table that reads out of the grant itself.
    readable = granted | {table.id}
    hidden: Set[int] = set()
    own_field_ids: Set[int] = set()

    for field_id, table_id, link_row_table_id in LinkRowField.objects.filter(
        table_id__in=readable
    ).values_list("id", "table_id", "link_row_table_id"):
        if table_id == table.id:
            own_field_ids.add(field_id)
        if link_row_table_id not in granted:
            hidden.add(field_id)

    # Formulas, lookups, rollups and counts all land in the dependency graph,
    # so one query covers every type that can read across a table boundary --
    # including types added later.
    dependants = defaultdict(set)
    for (
        dependant_id,
        table_id,
        target_id,
        target_table_id,
        via_id,
        via_table_id,
    ) in FieldDependency.objects.filter(dependant__table_id__in=readable).values_list(
        "dependant_id",
        "dependant__table_id",
        "dependency_id",
        "dependency__table_id",
        "via_id",
        "via__link_row_table_id",
    ):
        if table_id == table.id:
            own_field_ids.add(dependant_id)
        if target_id is not None:
            dependants[target_id].add(dependant_id)
            if target_table_id not in readable:
                hidden.add(dependant_id)
        if via_id is not None:
            dependants[via_id].add(dependant_id)
            if via_table_id not in granted:
                hidden.add(dependant_id)

    # Whatever reads a hidden field shows its value as well.
    unvisited = list(hidden)
    while unvisited:
        for dependant_id in dependants[unvisited.pop()] - hidden:
            hidden.add(dependant_id)
            unvisited.append(dependant_id)

    return hidden & own_field_ids


def may_know_public_link(user: Any, table: Any) -> bool:
    """Whether the public page of a view of `table` shows `user` nothing new.

    It shows its fields to everyone with the link, also the ones hidden from a guest.
    """

    return not hidden_field_ids_for_guest(user, table)


def guest_ids_without_field(
    user_ids: Iterable[int], table: Any, field_id: int
) -> Set[int]:
    """The guests among `user_ids` that may not see the field, or even its table."""

    from django.contrib.auth import get_user_model

    user_ids = set(user_ids)
    workspace_id = table.database.workspace_id
    roles = workspace_roles(workspace_id, user_ids)
    guest_ids = {
        user_id
        for user_id in user_ids
        if roles[user_id] == WORKSPACE_USER_PERMISSION_GUEST
    }
    if not guest_ids:
        return set()

    grants = table_grants_for(workspace_id, guest_ids)
    guests = get_user_model().objects.filter(
        id__in=[user_id for user_id in guest_ids if table.id in grants[user_id]]
    )
    return guest_ids - {
        guest.id
        for guest in guests
        if field_id not in hidden_field_ids_for_guest(guest, table)
    }
