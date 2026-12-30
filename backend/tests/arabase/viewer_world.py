"""What the tests of the read-only workspace role work with."""

from django.shortcuts import reverse

from jadawel.core.cache import local_cache
from jadawel.core.handler import CoreHandler
from jadawel.core.models import WorkspaceUser

DB = "api:database:"


class World:
    """One workspace with a bit of everything, a member and a viewer."""

    def __init__(self, data_fixture, api_client):
        self.fixture = fixture = data_fixture
        self.client = api_client
        self.admin, self.admin_token = fixture.create_user_and_token()
        self.workspace = fixture.create_workspace(user=self.admin)
        self.member, self.member_token = self.add_user("MEMBER")
        self.viewer, self.viewer_token = self.add_user("VIEWER")

        self.database = fixture.create_database_application(workspace=self.workspace)
        self.table = fixture.create_database_table(database=self.database)
        self.name = fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        self.city = fixture.create_text_field(table=self.table, name="City")
        self.model = self.table.get_model()
        self.row = self.model.objects.create(**{self.name.db_column: "first"})
        self.other_row = self.model.objects.create(**{self.name.db_column: "second"})
        self.grid = fixture.create_grid_view(table=self.table)
        self.form = fixture.create_form_view(table=self.table, public=False)
        fixture.create_form_view_field_option(
            self.form, self.name, enabled=True, required=False
        )
        self.filter = fixture.create_view_filter(
            view=self.grid, field=self.name, type="contains", value=""
        )
        self.sort = fixture.create_view_sort(view=self.grid, field=self.name)
        self.webhook = fixture.create_table_webhook(table=self.table, user=self.admin)
        self.snapshot = fixture.create_snapshot(
            user=self.admin,
            snapshot_from_application=self.database,
            snapshot_to_application=fixture.create_database_application(workspace=None),
            created_by=self.admin,
            name="Before",
        )

        self.dashboard = fixture.create_dashboard_application(workspace=self.workspace)
        self.widget = fixture.create_summary_widget(dashboard=self.dashboard)

        self.builder = fixture.create_builder_application(workspace=self.workspace)
        self.page = fixture.create_builder_page(builder=self.builder)
        self.element = fixture.create_builder_button_element(page=self.page)
        self.integration = fixture.create_local_jadawel_integration(
            application=self.builder, user=self.admin, authorized_user=self.admin
        )

        self.automation = fixture.create_automation_application(
            workspace=self.workspace
        )
        self.workflow = fixture.create_automation_workflow(
            automation=self.automation, create_trigger=True
        )
        self.node = self.workflow.get_trigger()

    def add_user(self, permissions):
        user, token = self.fixture.create_user_and_token()
        self.fixture.create_user_workspace(
            workspace=self.workspace, user=user, permissions=permissions
        )
        return user, token

    def set_role(self, user, permissions):
        """What an administrator does on the members page."""

        CoreHandler().update_workspace_user(
            self.admin,
            WorkspaceUser.objects.get(user=user, workspace=self.workspace),
            permissions=permissions,
        )
        # The next check is another request.
        local_cache.clear()

    def request(self, token, method, url_name, kwargs=None, body=None, **extra):
        return getattr(self.client, method)(
            reverse(url_name, kwargs=kwargs or {}),
            body,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
            **extra,
        )

    def value(self, row=None, field=None):
        row = self.model.objects.get(id=(row or self.row).id)
        return getattr(row, (field or self.name).db_column)
