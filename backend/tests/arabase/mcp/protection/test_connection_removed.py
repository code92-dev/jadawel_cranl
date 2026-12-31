"""What happens to a page when the connection that made it is removed."""

from django.urls import reverse

import pytest

from arabase.mcp.page import services
from arabase.mcp.protection.models import MCPProtectedField
from arabase.views.models import HtmlPageView

pytestmark = pytest.mark.django_db
HTML = "<!doctype html><body>page</body>"


class Made:
    """A page an assistant made on a table, and the assistant's connection."""

    def __init__(self, data_fixture, api_client):
        self.fixture, self.api = data_fixture, api_client
        self.user, self.token = data_fixture.create_user_and_token()
        self.workspace = data_fixture.create_workspace(user=self.user)
        database = data_fixture.create_database_application(workspace=self.workspace)
        self.table = data_fixture.create_database_table(database=database)
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        self.salary = data_fixture.create_text_field(table=self.table, name="Salary")
        self.endpoint = self.connection()

    def connection(self):
        return self.fixture.create_mcp_endpoint(
            user=self.user, workspace=self.workspace
        )

    def protect(self, endpoint):
        MCPProtectedField.objects.create(
            policy=endpoint.arabase_protection_policy, field=self.salary
        )

    def page(self):
        result = services.create_page_view(
            self.user,
            self.workspace,
            self.table.id,
            "Page",
            html=HTML,
            endpoint=self.endpoint,
        )
        self.view = HtmlPageView.objects.get(id=result["view_id"])

    def status(self):
        return self.api.get(
            reverse(
                "api:database:views:html_page:list", kwargs={"view_id": self.view.id}
            ),
            HTTP_AUTHORIZATION=f"JWT {self.token}",
        ).status_code


@pytest.fixture
def made(data_fixture, api_client):
    return Made(data_fixture, api_client)


def test_a_page_with_nothing_protected_stays_open(made):
    made.page()
    made.endpoint.delete()
    assert made.status() == 200


def test_a_page_that_had_protected_fields_stays_closed(made):
    made.protect(made.endpoint)
    made.page()
    assert made.status() == 200
    made.endpoint.delete()
    assert made.status() == 423


def test_a_field_protected_after_the_page_was_made_counts(made):
    made.page()
    made.protect(made.endpoint)
    made.endpoint.delete()
    assert made.status() == 423


def test_a_field_another_connection_protects_counts(made):
    made.page()
    other = made.connection()
    made.protect(other)
    made.endpoint.delete()
    assert made.status() == 423


def test_a_page_with_no_record_of_its_making_stays_closed(made):
    made.page()
    made.view.mcp_artifact_audit_events.all().delete()
    made.endpoint.delete()
    assert made.status() == 423
