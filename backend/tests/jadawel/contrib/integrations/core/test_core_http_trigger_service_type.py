from unittest.mock import MagicMock
from uuid import uuid4

from django.test import override_settings

import pytest

from jadawel.contrib.integrations.core.exceptions import (
    CoreHTTPTriggerServiceDoesNotExist,
    CoreHTTPTriggerServiceMethodNotAllowed,
)
from jadawel.contrib.integrations.core.service_types import CoreHTTPTriggerServiceType
from jadawel.core.registries import ImportExportConfig
from jadawel.core.services.handler import ServiceHandler
from jadawel.test_utils.pytest_conftest import fake_import_formula


@override_settings(AUTOMATION_WORKFLOW_RESPONSE_TIMEOUT_MAX_SECONDS=42)
def test_response_timeout_serializer_uses_configured_maximum():
    field = CoreHTTPTriggerServiceType().serializer_field_overrides[
        "response_timeout_seconds"
    ]

    assert field.default == 10
    assert field.max_value == 42


@pytest.mark.django_db
def test_generate_schema(data_fixture):
    trigger_node = data_fixture.create_http_trigger_node(
        service_kwargs={"is_public": True},
    )
    service = trigger_node.service
    service.sample_data = {
        "data": {
            "body": {"foo": "bar"},
            "method": "GET",
            "headers": {
                "Host": "localhost:8000",
                "User-Agent": "PostmanRuntime/7.48.0",
                "X-Custom-Header": "baz",
            },
            "raw_body": '{"foo": "bar"}',
            "user_agent": "PostmanRuntime/7.48.0",
            "remote_addr": "172.24.0.1",
            "query_params": {"test": "true"},
        },
        "status": 200,
        "output_uid": "",
    }
    service.save()

    json_schema = "http://json-schema.org/schema#"
    assert CoreHTTPTriggerServiceType().generate_schema(service) == {
        "properties": {
            "body": {
                "$schema": json_schema,
                "properties": {"foo": {"type": "string"}},
                "required": ["foo"],
                "title": "Body",
                "type": "object",
            },
            "headers": {
                "$schema": json_schema,
                "properties": {
                    "Host": {"type": "string"},
                    "User-Agent": {"type": "string"},
                    "X-Custom-Header": {"type": "string"},
                },
                "required": [
                    "Host",
                    "User-Agent",
                    "X-Custom-Header",
                ],
                "title": "Headers",
                "type": "object",
            },
            "query_params": {
                "$schema": json_schema,
                "properties": {"test": {"type": "string"}},
                "required": ["test"],
                "title": "Query parameters",
                "type": "object",
            },
            "raw_body": {
                "title": "Raw body",
                "type": "string",
            },
        },
        "title": f"Service{service.id}Schema",
        "type": "object",
    }


@pytest.mark.django_db
def test_process_webhook_request_raises_if_invalid_service(data_fixture):
    invalid_uid = uuid4()
    with pytest.raises(CoreHTTPTriggerServiceDoesNotExist) as e:
        CoreHTTPTriggerServiceType().process_webhook_request(invalid_uid, {}, True)

    assert str(e.value) == f"The webhook service {invalid_uid} does not exist."


@pytest.mark.django_db
def test_process_webhook_request_raises_if_exclude_get(data_fixture):
    trigger_node = data_fixture.create_http_trigger_node(
        service_kwargs={"is_public": True, "exclude_get": True},
    )
    service = trigger_node.service

    with pytest.raises(CoreHTTPTriggerServiceMethodNotAllowed) as e:
        CoreHTTPTriggerServiceType().process_webhook_request(
            service.uid, {"method": "GET"}, False
        )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "is_public,simulate",
    [
        (True, True),
        (False, False),
    ],
)
def test_process_webhook_request_raises_if_missing_service(
    data_fixture, is_public, simulate
):
    trigger_node = data_fixture.create_http_trigger_node(
        service_kwargs={"is_public": is_public},
    )
    service = trigger_node.service

    service_type = CoreHTTPTriggerServiceType()

    with pytest.raises(CoreHTTPTriggerServiceDoesNotExist):
        service_type.process_webhook_request(service.uid, {"method": "GET"}, simulate)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "is_public,simulate",
    [
        (True, False),
        (False, True),
    ],
)
def test_process_webhook_request_calls_on_event(data_fixture, is_public, simulate):
    trigger_node = data_fixture.create_http_trigger_node(
        service_kwargs={"is_public": is_public},
    )
    service = trigger_node.service

    service_type = CoreHTTPTriggerServiceType()
    service_type.on_event = MagicMock()

    service_type.process_webhook_request(service.uid, {"method": "GET"}, simulate)

    service_type.on_event.assert_called_once_with(
        [service],
        {"method": "GET"},
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "is_publishing",
    [True, False],
)
def test_import_serialized_sets_is_public(data_fixture, is_publishing):
    trigger_node = data_fixture.create_http_trigger_node()
    service = trigger_node.service

    service_type = CoreHTTPTriggerServiceType()

    serialized_service = service_type.export_serialized(service)
    assert serialized_service["is_public"] is False

    import_export_config = ImportExportConfig(
        include_permission_data=True,
        reduce_disk_space_usage=False,
        exclude_sensitive_data=False,
        is_publishing=is_publishing,
    )
    instance = service_type.import_serialized(
        None,
        serialized_service,
        {},
        import_export_config,
        import_formula=fake_import_formula,
    )

    assert instance.is_public is is_publishing


@pytest.mark.django_db
@pytest.mark.parametrize(
    "config_kwargs,keeps_uid",
    [
        ({"is_publishing": True}, True),
        ({"is_duplicate": True}, False),
        ({}, False),
    ],
)
def test_import_serialized_keeps_the_uid_only_when_publishing(
    data_fixture, config_kwargs, keeps_uid
):
    """
    The newest public service with a uid receives that URL's requests, so an import
    that kept the uid could take over the webhook of the exported workflow.
    """

    service = data_fixture.create_http_trigger_node().service
    service_type = CoreHTTPTriggerServiceType()
    serialized_service = service_type.export_serialized(service)

    instance = service_type.import_serialized(
        None,
        {**serialized_service, "is_public": True},
        {},
        ImportExportConfig(include_permission_data=False, **config_kwargs),
        import_formula=fake_import_formula,
    )

    assert (str(instance.uid) == str(service.uid)) is keeps_uid
    assert instance.is_public is keeps_uid


@pytest.mark.django_db
def test_uid_is_left_out_of_exports_without_sensitive_data(data_fixture):
    service = data_fixture.create_http_trigger_node().service
    service_type = CoreHTTPTriggerServiceType()

    def export(**kwargs):
        return service_type.export_serialized(
            service, ImportExportConfig(include_permission_data=False, **kwargs)
        )

    assert export(exclude_sensitive_data=True)["uid"] is None
    assert export(exclude_sensitive_data=False)["uid"] == str(service.uid)


@pytest.mark.django_db
def test_uid_cannot_be_chosen_by_the_client(data_fixture):
    victim = data_fixture.create_http_trigger_node().service
    service = data_fixture.create_http_trigger_node().service.specific
    uid = service.uid
    service_type = CoreHTTPTriggerServiceType()

    request_serializer = service_type.get_serializer_class(request_serializer=True)
    assert "uid" not in request_serializer().fields
    assert "uid" in service_type.get_serializer_class()().fields

    ServiceHandler().update_service(service_type, service, uid=str(victim.uid))

    service.refresh_from_db()
    assert service.uid == uid
