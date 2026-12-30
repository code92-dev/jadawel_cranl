from io import StringIO

from django.core.management import call_command

import pytest

from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.data_sources.service import DataSourceService
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.elements.service import ElementService
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.pages.service import PageService
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.contrib.builder.workflow_actions.service import (
    BuilderWorkflowActionService,
)
from jadawel.contrib.database.table.handler import TableHandler
from jadawel.core.integrations.models import Integration
from jadawel.core.integrations.service import IntegrationService
from jadawel.core.models import TrashEntry

MODELS = [Page, Element, DataSource, BuilderWorkflowAction, Integration]


def run(*args):
    out = StringIO()
    call_command("empty_builder_trash", *args, stdout=out)
    return out.getvalue()


def get_ids():
    return [set(m.objects_and_trash.values_list("id", flat=True)) for m in MODELS]


@pytest.fixture
def trash(data_fixture):
    """
    One of everything in the trash, next to one of everything that is not.
    """

    user = data_fixture.create_user()
    builder = data_fixture.create_builder_application(user=user)

    def create(page):
        container = data_fixture.create_builder_column_element(page=page)
        data_fixture.create_builder_heading_element(
            page=page, parent_element=container, place_in_container="0"
        )
        button = data_fixture.create_builder_button_element(page=page)
        action = data_fixture.create_notification_workflow_action(
            page=page, element=button, event="click"
        )
        integration = data_fixture.create_local_jadawel_integration(
            application=builder, user=user
        )
        data_source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
            page=page, integration=integration
        )
        return container, action, integration, data_source

    page = data_fixture.create_builder_page(builder=builder)
    create(page)
    live = get_ids()
    container, action, integration, data_source = create(page)
    kept_button = action.element
    ElementService().delete_element(user, container)
    BuilderWorkflowActionService().delete_workflow_action(user, action)
    DataSourceService().delete_data_source(user, data_source)
    IntegrationService().delete_integration(user, integration)
    trashed_page = data_fixture.create_builder_page(builder=builder)
    create(trashed_page)
    PageService().delete_page(user, trashed_page)
    # The integration made along with the trashed page isn't in the trash itself.
    live[1].add(kept_button.id)
    live[4] = set(Integration.objects.values_list("id", flat=True))

    # What the old version does know about stays.
    table = data_fixture.create_database_table(user=user)
    TableHandler().delete_table(user, table)
    return live


@pytest.mark.django_db
def test_dry_run_only_counts(trash):
    before = get_ids()
    entries = TrashEntry.objects.count()

    output = run()

    assert get_ids() == before
    assert TrashEntry.objects.count() == entries == 6
    assert "builder_page: 1 trash entries" in output
    assert "builder_element: 1 trash entries" in output
    assert "builder_data_source: 1 trash entries" in output
    assert "builder_workflow_action: 1 trash entries" in output
    assert "integration: 1 trash entries" in output
    assert "--yes" in output


@pytest.mark.django_db
def test_yes_deletes_what_the_old_version_does_not_know(trash):
    output = run("--yes")

    assert get_ids() == trash
    assert [e.trash_item_type for e in TrashEntry.objects.all()] == ["table"]
    assert "builder_page: 1 trash entries" in output

    # Nothing is left for a second run.
    assert "builder_page: 0 trash entries" in run("--yes")


@pytest.mark.django_db
def test_items_without_an_entry_are_deleted_too(trash):
    TrashEntry.objects.exclude(trash_item_type="table").delete()

    run("--yes")

    assert get_ids() == trash
