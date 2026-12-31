from django.urls import include, path

from channels.db import database_sync_to_async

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
        what is served there still has the fields that are hidden from them. An edit
        link makes no difference: it is taken out of the answer."""

        from arabase.table_access.hidden_fields import field_ids_outside_the_grant

        return bool(field_ids_outside_the_grant(user, table))

    def may_write_by_form(self, user, table):
        """Core hook: a viewer changes nothing as a member of the workspace, and
        neither does a guest who only reads the table."""

        from arabase.permissions.edit_row_links import may_write_rows

        return may_write_rows(user, table)

    def may_edit_row_by_form(self, user, form):
        """Core hook: the link of a row gives nobody who is signed in more than they
        have without it."""

        from arabase.permissions.edit_row_links import is_edit_link_out_of_reach

        return not is_edit_link_out_of_reach(user, form.table, form)

    def get_user_ids_without_field(self, user_ids, table, field_id):
        """Core hook: the same for one field and the recipients of a notification."""

        from arabase.table_access.hidden_fields import guest_ids_without_field

        return guest_ids_without_field(user_ids, table, field_id)

    async def filter_realtime_message(self, user, message):
        """Core hook: what a viewer may not get of a message that isn't about a table,
        such as the changed step of an automation with the result of its last test."""

        from arabase.permissions.stored_edit_links import (
            may_hold_edit_links,
            realtime_message_without_edit_links,
        )

        if user is None or not may_hold_edit_links(message):
            return message
        return await database_sync_to_async(realtime_message_without_edit_links)(
            user, message
        )

    def get_api_urls(self):
        return [
            path(
                "arabase/",
                include("arabase.api.urls", namespace=self.type),
            ),
        ]
