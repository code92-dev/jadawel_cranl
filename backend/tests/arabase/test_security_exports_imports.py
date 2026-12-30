"""
An export is a file that gets shared: it must not hold the secrets of the workspace it
comes from. An import is a file anyone can write: it must not reach anything outside of
what it holds.
"""

import json

from django.core.files.base import ContentFile

import pytest

from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.contrib.dashboard.data_sources.models import DashboardDataSource
from jadawel.contrib.database.data_sync.models import (
    ICalCalendarDataSync,
    PostgreSQLDataSync,
)
from jadawel.contrib.database.data_sync.registries import data_sync_type_registry
from jadawel.contrib.database.table.handler import TableHandler
from jadawel.contrib.integrations.core.models import (
    CoreHTTPRequestService,
    CoreResponseService,
    SMTPIntegration,
)
from jadawel.contrib.integrations.local_jadawel.models import (
    LocalJadawelAggregateRows,
    LocalJadawelListRows,
)
from jadawel.core.formula.types import JadawelFormulaObject
from jadawel.core.import_export.handler import ImportExportHandler
from jadawel.core.registries import ImportExportConfig, application_type_registry
from jadawel.core.services.models import Service
from jadawel.core.storage import get_default_storage

SECRET = "s3cret-value"

SHARED = {"include_permission_data": False}
DUPLICATE = {
    "include_permission_data": True,
    "is_duplicate": True,
    "exclude_sensitive_data": False,
}


def _export(application, config):
    config = ImportExportConfig(**config)
    exported = application_type_registry.get(
        application.get_type().type
    ).export_serialized(application, config)
    return json.loads(json.dumps(exported))


def _import(workspace, exported, config=SHARED):
    return application_type_registry.get(exported["type"]).import_serialized(
        workspace, json.loads(json.dumps(exported)), ImportExportConfig(**config), {}
    )


def _import_file(user, workspace, *exported):
    """Imports the applications the way an uploaded file is."""

    storage = get_default_storage()
    applications = {}
    for index, application in enumerate(exported):
        name = f"app_{index}.json"
        storage.save(
            f"security_import/{name}", ContentFile(json.dumps(application).encode())
        )
        applications.setdefault(application["type"], {"items": []})["items"].append(
            {
                "id": application["id"],
                "type": application["type"],
                "files": {"schema": name},
            }
        )
    return ImportExportHandler().import_multiple_applications(
        user,
        workspace,
        {"applications": applications},
        "security_import",
        ImportExportConfig(**SHARED),
        None,
        storage,
    )


def _formula(value):
    # Importing a formula writes it again without the optional spaces.
    return JadawelFormulaObject.to_formula(value)["formula"].replace(" ", "")


def _fill_http_request(service, reference):
    for related in (service.headers, service.query_params, service.form_data):
        related.create(key="literal", value=f"'{SECRET}'")
        related.create(key="raw", value=JadawelFormulaObject.create(SECRET, mode="raw"))
        related.create(key="mixed", value=f"concat('{SECRET}', {reference})")
        related.create(key="reference", value=reference)
    service.url = "'https://example.com/hook'"
    service.body_content = f"'{SECRET}'"
    service.sample_data = {
        "data": {"body": {"token": SECRET, "n": 3, "l": [True]}, "headers": {}},
        "output_uid": "uid",
        "status": 200,
    }
    service.save()


def _assert_http_request_without_secrets(service, reference):
    service = CoreHTTPRequestService.objects.get(id=service.id)
    assert service.url["formula"] == "'https://example.com/hook'"
    assert service.body_content["formula"] == ""
    assert service.sample_data == {
        "data": {"body": {"token": "Example", "n": 0, "l": [False]}, "headers": {}},
        "output_uid": "uid",
        "status": 200,
    }
    for related in (service.headers, service.query_params, service.form_data):
        # The keys stay, so it's clear what must be filled in again.
        assert [(row.key, _formula(row.value)) for row in related.order_by("id")] == [
            ("literal", ""),
            ("raw", ""),
            ("mixed", ""),
            ("reference", reference),
        ]


def _assert_http_request_untouched(service, original):
    service = CoreHTTPRequestService.objects.get(id=service.id)
    assert service.body_content["formula"] == f"'{SECRET}'"
    assert service.sample_data == original.sample_data
    for name in ("headers", "query_params", "form_data"):
        # The ids of a reference may have changed, but not the texts.
        copies = [_formula(r.value) for r in getattr(service, name).order_by("id")]
        assert len(copies) == 4
        assert (
            copies[:2]
            == [_formula(r.value) for r in getattr(original, name).order_by("id")][:2]
        )
        assert SECRET in copies[2]


@pytest.mark.django_db
def test_dashboard_export_leaves_out_secrets(data_fixture):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    dashboard = data_fixture.create_dashboard_application(
        user=user, workspace=workspace
    )
    data_fixture.create_smtp_integration(
        application=dashboard, host="smtp.example.com", password=SECRET
    )
    data_source = data_fixture.create_dashboard_local_jadawel_list_rows_data_source(
        dashboard=dashboard
    )
    Service.objects.filter(id=data_source.service_id).update(
        sample_data={"data": {"results": [{"Name": SECRET}]}}
    )

    shared = _export(dashboard, SHARED)
    assert SECRET not in json.dumps(shared)
    _import(workspace, shared)

    copy = _import(workspace, _export(dashboard, DUPLICATE), DUPLICATE)
    assert SMTPIntegration.objects.get(application=copy).password == SECRET
    assert SECRET in json.dumps(
        DashboardDataSource.objects.get(dashboard=copy).service.sample_data
    )


@pytest.mark.django_db
def test_builder_export_leaves_out_secrets(data_fixture):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    builder = data_fixture.create_builder_application(user=user, workspace=workspace)
    page = data_fixture.create_builder_page(user=user, builder=builder)
    reference = "get('page_parameter.id')"
    action_service = data_fixture.create_core_http_request_service()
    _fill_http_request(action_service, reference)
    data_fixture.create_core_http_request_workflow_action(
        page=page,
        element=data_fixture.create_builder_button_element(page=page),
        service=action_service,
    )
    source_service = data_fixture.create_core_http_request_service()
    _fill_http_request(source_service, reference)
    data_fixture.create_builder_data_source(page=page, service=source_service)

    def services_of(application):
        return [
            BuilderWorkflowAction.objects.get(
                page__builder=application
            ).specific.service,
            DataSource.objects.get(page__builder=application).service,
        ]

    shared = _export(builder, SHARED)
    assert SECRET not in json.dumps(shared)
    for service in services_of(_import(workspace, shared)):
        _assert_http_request_without_secrets(service, reference)

    copy = _import(workspace, _export(builder, DUPLICATE), DUPLICATE)
    for service in services_of(copy):
        _assert_http_request_untouched(service, source_service)


@pytest.mark.django_db
def test_automation_export_leaves_out_secrets(data_fixture):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    automation = data_fixture.create_automation_application(
        user=user, workspace=workspace
    )
    workflow = data_fixture.create_automation_workflow(
        automation=automation, trigger_type="email_trigger"
    )
    trigger_node = workflow.get_trigger()
    trigger = trigger_node.service.specific
    trigger.sample_data = {"_error": SECRET}
    trigger.save()
    request = data_fixture.create_automation_node(
        workflow=workflow, type="http_request"
    ).service.specific
    _fill_http_request(request, f"get('previous_node.{trigger_node.id}.subject')")
    response = data_fixture.create_core_response_action_node(
        workflow=workflow
    ).service.specific
    response.headers.create(key="X-Api-Key", value=f"'{SECRET}'")

    shared = _export(automation, SHARED)
    assert SECRET not in json.dumps(shared)
    # The token is all it takes to send an email to the workflow.
    assert trigger.token not in json.dumps(shared)

    copy = _import(workspace, shared)
    imported = {
        node.get_type().type: node
        for node in AutomationNode.objects.filter(workflow__automation=copy)
    }
    nodes = {type_: node.service.specific for type_, node in imported.items()}
    _assert_http_request_without_secrets(
        nodes["http_request"],
        f"get('previous_node.{imported['email_trigger'].id}.subject')",
    )
    assert nodes["email_trigger"].token not in (None, "", trigger.token)
    assert nodes["email_trigger"].sample_data is None
    header = CoreResponseService.objects.get(id=nodes["response"].id).headers.get()
    assert header.key == "X-Api-Key"
    assert header.value["formula"] == ""

    copy = _import(workspace, _export(automation, DUPLICATE), DUPLICATE)
    _assert_http_request_untouched(
        CoreHTTPRequestService.objects.get(
            automation_workflow_node__workflow__automation=copy
        ),
        request,
    )


@pytest.mark.django_db
def test_postgresql_data_sync_can_be_exported_without_password(data_fixture):
    table = data_fixture.create_database_table()
    values = {
        "postgresql_host": "db.example.com",
        "postgresql_username": "me",
        "postgresql_database": "shop",
        "postgresql_table": "orders",
    }
    data_sync = PostgreSQLDataSync.objects.create(
        table=table, postgresql_password=SECRET, **values
    )
    data_sync_type = data_sync_type_registry.get("postgresql")

    def copy(**config):
        config = ImportExportConfig(include_permission_data=False, **config)
        exported = json.loads(
            json.dumps(data_sync_type.export_serialized(data_sync, config))
        )
        return data_sync_type.import_serialized(
            data_fixture.create_database_table(), exported, {}, config
        )

    shared = copy()
    assert shared.postgresql_password == ""
    assert {name: getattr(shared, name) for name in values} == values
    assert copy(exclude_sensitive_data=False).postgresql_password == SECRET
    # Without a config, like a duplicate, everything is kept.
    assert SECRET in json.dumps(data_sync_type.export_serialized(data_sync))

    # The export of the whole database passes its configuration on.
    database = table.database
    assert "db.example.com" in json.dumps(_export(database, SHARED))
    assert SECRET not in json.dumps(_export(database, SHARED))
    assert SECRET in json.dumps(_export(database, DUPLICATE))


@pytest.fixture
def victim(data_fixture):
    """Another workspace, with a table and an integration that can read it."""

    class Victim:
        user = data_fixture.create_user()

        def __init__(self):
            self.workspace = data_fixture.create_workspace(user=self.user)
            self.table, self.fields, _ = data_fixture.build_table(
                user=self.user,
                database=data_fixture.create_database_application(
                    user=self.user, workspace=self.workspace
                ),
                columns=[("Salary", "text")],
                rows=[["1000"]],
            )
            self.view = data_fixture.create_grid_view(table=self.table, user=self.user)
            self.integration = data_fixture.create_local_jadawel_integration(
                application=data_fixture.create_builder_application(
                    user=self.user, workspace=self.workspace
                ),
                user=self.user,
                authorized_user=self.user,
            )

    return Victim()


def _use_integration(exported, integration_id):
    """Points every service of the export at the given integration."""

    # At least one integration must be in the file for the import to look any up.
    assert exported["integrations"]

    def walk(value):
        if isinstance(value, dict):
            if "integration_id" in value:
                value["integration_id"] = integration_id
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(exported)
    assert f'"integration_id": {integration_id}' in json.dumps(exported)
    return exported


@pytest.mark.django_db
@pytest.mark.parametrize("app_type", ["builder", "dashboard", "automation"])
def test_import_cannot_use_the_integration_of_another_workspace(
    data_fixture, victim, app_type
):
    attacker = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=attacker)
    if app_type == "builder":
        application = data_fixture.create_builder_application(
            user=attacker, workspace=workspace
        )
        page = data_fixture.create_builder_page(user=attacker, builder=application)
        data_fixture.create_builder_local_jadawel_list_rows_data_source(page=page)
        data_fixture.create_local_jadawel_create_row_workflow_action(
            page=page, element=data_fixture.create_builder_button_element(page=page)
        )
    elif app_type == "dashboard":
        application = data_fixture.create_dashboard_application(
            user=attacker, workspace=workspace
        )
        data_fixture.create_dashboard_local_jadawel_list_rows_data_source(
            dashboard=application
        )
    else:
        application = data_fixture.create_automation_application(
            user=attacker, workspace=workspace
        )
        data_fixture.create_local_jadawel_integration(application=application)
        workflow = data_fixture.create_automation_workflow(automation=application)
        data_fixture.create_local_jadawel_create_row_action_node(workflow=workflow)

    before = set(Service.objects.values_list("id", flat=True))
    crafted = _use_integration(_export(application, SHARED), victim.integration.id)
    _import(workspace, crafted)

    imported = Service.objects.exclude(id__in=before)
    assert imported.count() >= 1
    assert set(imported.values_list("integration_id", flat=True)) == {None}


@pytest.mark.django_db
def test_import_skips_an_integration_that_no_longer_exists(data_fixture):
    """It used to stop the whole import."""

    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    builder = data_fixture.create_builder_application(user=user, workspace=workspace)
    page = data_fixture.create_builder_page(user=user, builder=builder)
    data_fixture.create_builder_local_jadawel_list_rows_data_source(page=page)
    exported = _use_integration(_export(builder, SHARED), 987654321)

    copy = _import(workspace, exported)
    assert DataSource.objects.get(page__builder=copy).service.integration is None


@pytest.mark.django_db
def test_imported_file_cannot_point_at_the_tables_of_another_workspace(
    data_fixture, victim, use_tmp_media_root
):
    attacker = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=attacker)
    builder = data_fixture.create_builder_application(
        user=attacker, workspace=workspace
    )
    page = data_fixture.create_builder_page(user=attacker, builder=builder)
    source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
        page=page, table=victim.table, view=victim.view
    )
    field = victim.fields[0]
    data_fixture.create_local_jadawel_table_service_filter(
        service=source.service.specific, field=field, value="1", order=0
    )
    data_fixture.create_local_jadawel_table_service_sort(
        service=source.service.specific, field=field, order_by="ASC", order=0
    )
    data_fixture.create_builder_data_source(
        page=page,
        service=data_fixture.create_local_jadawel_aggregate_rows_service(
            table=victim.table,
            field=field,
            aggregation_type="count",
            integration=source.service.integration,
        ),
    )
    action = data_fixture.create_local_jadawel_create_row_workflow_action(
        page=page, element=data_fixture.create_builder_button_element(page=page)
    )
    action.service.specific.field_mappings.create(field=field, value="'1'")
    action.service.specific.__class__.objects.update(table=victim.table)
    workflow = data_fixture.create_automation_workflow(
        automation=data_fixture.create_automation_application(
            user=attacker, workspace=workspace
        ),
        trigger_type="local_jadawel_rows_created",
        trigger_service_kwargs={"table": victim.table},
    )

    before = set(Service.objects.values_list("id", flat=True))
    _import_file(
        attacker,
        workspace,
        _export(builder, SHARED),
        _export(workflow.automation, SHARED),
    )

    imported = [s.specific for s in Service.objects.exclude(id__in=before)]
    assert len(imported) >= 4
    for service in imported:
        assert service.table_id is None, service
        if isinstance(service, LocalJadawelListRows):
            assert service.view_id is None
            assert not service.service_filters.exists()
            assert not service.service_sorts.exists()
        elif isinstance(service, LocalJadawelAggregateRows):
            assert service.field_id is None
        elif hasattr(service, "field_mappings"):
            assert not service.field_mappings.exists()


@pytest.mark.django_db
def test_imported_file_with_its_database_keeps_its_links(
    data_fixture, use_tmp_media_root
):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    database = data_fixture.create_database_application(user=user, workspace=workspace)
    table, fields, _ = data_fixture.build_table(
        user=user, database=database, columns=[("Name", "text")], rows=[["a"]]
    )
    view = data_fixture.create_grid_view(table=table, user=user)
    data_fixture.create_view_filter(view=view, field=fields[0], type="equal", value="a")
    data_fixture.create_view_sort(view=view, field=fields[0])
    builder = data_fixture.create_builder_application(user=user, workspace=workspace)
    page = data_fixture.create_builder_page(user=user, builder=builder)
    source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
        page=page, table=table, view=view
    )
    data_fixture.create_local_jadawel_table_service_filter(
        service=source.service.specific, field=fields[0], value="'a'", order=0
    )
    data_fixture.create_local_jadawel_table_service_sort(
        service=source.service.specific, field=fields[0], order_by="ASC", order=0
    )

    target = data_fixture.create_workspace(user=user)
    applications = _import_file(
        user, target, _export(builder, SHARED), _export(database, SHARED)
    )

    by_type = {a.specific.get_type().type: a.specific for a in applications}
    new_table = by_type["database"].table_set.get()
    new_view = new_table.view_set.get()
    assert new_view.viewfilter_set.count() == 1
    assert new_view.viewsort_set.count() == 1
    service = DataSource.objects.get(page__builder=by_type["builder"]).service.specific
    assert (service.table_id, service.view_id) == (new_table.id, new_view.id)
    new_field = new_table.field_set.get()
    assert service.service_filters.get().field_id == new_field.id
    assert service.service_sorts.get().field_id == new_field.id
    assert service.integration.application_id == by_type["builder"].id


@pytest.mark.django_db
def test_duplicated_table_keeps_the_password_of_its_data_sync(data_fixture):
    user = data_fixture.create_user()
    table = data_fixture.create_database_table(user=user)
    data_fixture.create_text_field(table=table, primary=True)
    PostgreSQLDataSync.objects.create(
        table=table, postgresql_host="db.example.com", postgresql_password=SECRET
    )

    copy = TableHandler().duplicate_table(user, table)

    assert copy.data_sync.specific.postgresql_password == SECRET


@pytest.mark.django_db
def test_shared_export_leaves_out_the_private_address_of_a_calendar(data_fixture):
    table = data_fixture.create_database_table()
    ICalCalendarDataSync.objects.create(
        table=table, ical_url=f"https://calendar.example.com/private-{SECRET}/basic.ics"
    )

    assert SECRET not in json.dumps(_export(table.database, SHARED))
    assert SECRET in json.dumps(_export(table.database, DUPLICATE))


@pytest.mark.django_db
def test_application_imported_into_its_own_workspace_keeps_its_links(
    data_fixture, use_tmp_media_root
):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    database = data_fixture.create_database_application(user=user, workspace=workspace)
    table, fields, _ = data_fixture.build_table(
        user=user, database=database, columns=[("Name", "text")], rows=[["a"]]
    )
    view = data_fixture.create_grid_view(table=table, user=user)
    builder = data_fixture.create_builder_application(user=user, workspace=workspace)
    page = data_fixture.create_builder_page(user=user, builder=builder)
    source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
        page=page, table=table, view=view
    )
    data_fixture.create_local_jadawel_table_service_filter(
        service=source.service.specific, field=fields[0], value="'a'", order=0
    )

    def imported_service(target, *exported):
        applications = _import_file(user, target, *exported)
        copy = next(
            a.specific for a in applications if a.specific.get_type().type == "builder"
        )
        return DataSource.objects.get(page__builder=copy).service.specific

    exported = _export(builder, SHARED)
    service = imported_service(workspace, exported)
    assert (service.table_id, service.view_id) == (table.id, view.id)
    assert service.service_filters.get().field_id == fields[0].id

    # With its database, it uses the new tables rather than the ones they're a copy of.
    service = imported_service(workspace, exported, _export(database, SHARED))
    assert service.table_id not in (None, table.id)
    assert service.service_filters.get().field.table_id == service.table_id

    # Another workspace of the same user doesn't have the table.
    other = data_fixture.create_workspace(user=user)
    service = imported_service(other, exported)
    assert (service.table_id, service.view_id) == (None, None)
