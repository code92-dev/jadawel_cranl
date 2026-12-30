from django.urls import include, path

from jadawel.core.registries import Plugin


class ArabasePlugin(Plugin):
    """Mount point for the Jadawel fork's own API routes.

    Jadawel's `plugin_registry` contributes its members' urls to the root
    urlconf, so registering here adds `/api/arabase/...` without editing
    `jadawel/config/urls.py` or `jadawel/api/urls.py`. Keeping our routes on a
    separate prefix also means an upstream route can never collide with ours.
    """

    type = "arabase"

    def get_hidden_field_ids(self, user, tables):
        """Core hook: hide fields that read outside a guest's granted tables, and the
        links with which a viewer could change a row.

        Called from `contrib/database/api/views/utils.py` for every field list
        and row payload. Returns an empty set per table for every normal member.
        """

        from arabase.permissions.edit_row_links import hidden_field_ids_for_viewer
        from arabase.table_access.hidden_fields import hidden_field_ids_for_guest

        for_viewer = hidden_field_ids_for_viewer(user, tables)
        return {
            table.id: hidden_field_ids_for_guest(user, table) | for_viewer[table.id]
            for table in tables
        }

    def is_visitor_of_table(self, user, table):
        """Core hook: a guest gets no view by its address that isn't shared, because
        what is served there still has the fields that are hidden from them. A viewer
        does: the edit link is taken out of the answer."""

        from arabase.table_access.hidden_fields import hidden_field_ids_for_guest

        return bool(hidden_field_ids_for_guest(user, table))

    def may_write_by_form(self, user, table):
        """Core hook: a viewer changes nothing as a member of the workspace."""

        from arabase.permissions.viewer_role import is_viewer

        return not is_viewer(user, table.database.workspace_id)

    def get_user_ids_without_field(self, user_ids, table, field_id):
        """Core hook: the same for one field and the recipients of a notification."""

        from arabase.table_access.hidden_fields import guest_ids_without_field

        return guest_ids_without_field(user_ids, table, field_id)

    def get_api_urls(self):
        return [
            path(
                "arabase/",
                include("arabase.api.urls", namespace=self.type),
            ),
        ]
