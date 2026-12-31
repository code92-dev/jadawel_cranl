import json
import socket
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import partial
from smtplib import (
    SMTPAuthenticationError,
    SMTPConnectError,
    SMTPNotSupportedError,
    SMTPServerDisconnected,
)
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Dict,
    Generator,
    List,
    Optional,
    Tuple,
)

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import IntegrityError, router, transaction
from django.db.models import Q, QuerySet
from django.urls import path
from django.utils import timezone
from django.utils.translation import gettext as _

from genson import SchemaBuilder
from loguru import logger
from requests import exceptions as request_exceptions
from rest_framework import serializers
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.utils.encoders import JSONEncoder

from advocate.connection import UnacceptableAddressException
from arabase.run_messages import run_message
from jadawel.config.celery import app as celery_app
from jadawel.contrib.automation.nodes.exceptions import (
    AutomationNodeMisconfiguredService,
)
from jadawel.contrib.integrations.core.api.inbound_email.views import (
    CoreInboundEmailWebhookView,
)
from jadawel.contrib.integrations.core.api.webhooks.views import CoreHTTPTriggerView
from jadawel.contrib.integrations.core.constants import (
    BODY_TYPE,
    HTTP_METHOD,
    PERIODIC_INTERVAL_CHOICES,
    PERIODIC_INTERVAL_MINUTE,
    RESPONSE_BODY_TYPE,
)
from jadawel.contrib.integrations.core.exceptions import (
    CoreHTTPTriggerServiceDoesNotExist,
    CoreHTTPTriggerServiceMethodNotAllowed,
    CoreInboundEmailTriggerServiceDoesNotExist,
)
from jadawel.contrib.integrations.core.inbound_email import (
    InboundEmail,
    InboundEmailAddress,
)
from jadawel.contrib.integrations.core.integration_types import SMTPIntegrationType
from jadawel.contrib.integrations.core.models import (
    CoreGotoService,
    CoreHTTPRequestService,
    CoreHTTPTriggerService,
    CoreInboundEmailTriggerService,
    CoreIteratorService,
    CorePeriodicService,
    CoreResponseHeader,
    CoreResponseService,
    CoreRouterService,
    CoreRouterServiceEdge,
    CoreSMTPEmailService,
    CoreStartWorkflowService,
    CoreWaitService,
    HTTPFormData,
    HTTPHeader,
    HTTPQueryParam,
    generate_inbound_email_token,
)
from jadawel.contrib.integrations.core.utils import calculate_next_periodic_run
from jadawel.contrib.integrations.utils import get_http_request_function
from jadawel.core.formula.types import (
    JADAWEL_FORMULA_MODE_ADVANCED,
    JADAWEL_FORMULA_MODE_RAW,
    JadawelFormulaObject,
)
from jadawel.core.formula.validator import (
    ensure_array,
    ensure_boolean,
    ensure_deserialized_json,
    ensure_email,
    ensure_integer,
    ensure_json_serializable,
    ensure_string,
)
from jadawel.core.models import Application
from jadawel.core.registries import ImportExportConfig
from jadawel.core.registry import Instance
from jadawel.core.services.dispatch_context import DispatchContext
from jadawel.core.services.exceptions import (
    InvalidContextContentDispatchException,
    RemoteUnreachableDispatchException,
    RuntimeDispatchException,
    ServiceImproperlyConfiguredDispatchException,
    UnexpectedDispatchException,
)
from jadawel.core.services.models import Service
from jadawel.core.services.registries import (
    DispatchTypes,
    ListServiceTypeMixin,
    ServiceType,
    TriggerServiceTypeMixin,
)
from jadawel.core.services.types import (
    DispatchResult,
    FormulaToResolve,
    PendingDispatch,
    ServiceDict,
)
from jadawel.version import VERSION as JADAWEL_VERSION

if TYPE_CHECKING:
    from jadawel.contrib.automation.history.models import AutomationWorkflowHistory


def ensure_http_status_code(value: Any) -> int:
    status_code = ensure_integer(value)
    if not 100 <= status_code <= 599:
        raise ValidationError("The value must be between 100 and 599.")
    return status_code


def ensure_http_header_value(value: Any) -> str:
    value = ensure_string(value)
    if "\r" in value or "\n" in value:
        raise ValidationError(
            "Header values cannot contain carriage returns or newlines."
        )
    return value


class CoreServiceType(ServiceType):
    """
    The base class for all core service types. Currently only used
    as a way to differentiate core and non-core service types.
    """


class CoreHTTPRequestServiceType(CoreServiceType):
    type = "http_request"
    model_class = CoreHTTPRequestService
    dispatch_types = [DispatchTypes.ACTION]

    allowed_fields = [
        "http_method",
        "url",
        "body_type",
        "body_content",
        "timeout",
    ]

    _serializer_field_names = [
        "http_method",
        "url",
        "headers",
        "query_params",
        "form_data",
        "body_type",
        "body_content",
        "timeout",
    ]

    request_serializer_field_names = [
        "http_method",
        "url",
        "headers",
        "query_params",
        "form_data",
        "body_type",
        "body_content",
        "timeout",
    ]

    class SerializedDict(ServiceDict):
        http_method: str
        url: str
        headers: List[Dict[str, str]]
        query_params: List[Dict[str, str]]
        form_data: List[Dict[str, str]]
        body_type: str
        body_content: str
        timeout: int

    simple_formula_fields = ["body_content", "url"]
    sensitive_fields = ["headers", "query_params", "form_data", "body_content"]

    @property
    def serializer_field_names(self):
        return self._serializer_field_names + self.default_serializer_field_names

    @property
    def serializer_field_overrides(self):
        from jadawel.contrib.integrations.core.api.serializers import (
            HTTPFormDataSerializer,
            HTTPHeaderSerializer,
            HTTPQueryParamSerializer,
        )
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            "http_method": serializers.ChoiceField(
                choices=HTTP_METHOD.choices,
                help_text=CoreHTTPRequestService._meta.get_field(
                    "http_method"
                ).help_text,
                required=False,
                default=HTTP_METHOD.GET,
            ),
            "url": FormulaSerializerField(
                help_text=CoreHTTPRequestService._meta.get_field("url").help_text,
                default="",
            ),
            "body_type": serializers.ChoiceField(
                choices=BODY_TYPE.choices,
                help_text=CoreHTTPRequestService._meta.get_field("body_type").help_text,
                required=False,
                default=BODY_TYPE.NONE,
            ),
            "body_content": FormulaSerializerField(
                help_text=CoreHTTPRequestService._meta.get_field(
                    "body_content"
                ).help_text,
                default="",
            ),
            "headers": HTTPHeaderSerializer(
                many=True,
                required=False,
                help_text="The headers for the request.",
            ),
            "query_params": HTTPQueryParamSerializer(
                many=True,
                required=False,
                help_text="The query params for the request.",
            ),
            "form_data": HTTPFormDataSerializer(
                many=True,
                required=False,
                help_text="The form data for the request.",
            ),
            "timeout": serializers.IntegerField(
                required=False,
                min_value=1,
                max_value=120,
                help_text=CoreHTTPRequestService._meta.get_field("timeout").help_text,
            ),
        }

    def get_undo_relations(self) -> Dict[str, List[str]]:
        return {
            **super().get_undo_relations(),
            "headers": ["key", "value"],
            "query_params": ["key", "value"],
            "form_data": ["key", "value"],
        }

    def after_create(
        self,
        instance: CoreHTTPRequestService,
        values: Dict,
    ):
        """Handles related fields"""

        if "form_data" in values:
            bulk_form_data = []
            # Bulk delete the existing ones on the service.
            instance.form_data.all().delete()

            for fdata in values["form_data"]:
                bulk_form_data.append(
                    HTTPFormData(
                        service=instance,
                        key=fdata["key"],
                        value=fdata["value"],
                    )
                )

            HTTPFormData.objects.bulk_create(bulk_form_data)

        if "headers" in values:
            bulk_headers = []
            # Bulk delete the existing headers on the service.
            instance.headers.all().delete()

            for header in values["headers"]:
                bulk_headers.append(
                    HTTPHeader(
                        service=instance,
                        key=header["key"],
                        value=header["value"],
                    )
                )

            HTTPHeader.objects.bulk_create(bulk_headers)

        if "query_params" in values:
            bulk_query_params = []
            # Bulk delete the existing headers on the service.
            instance.query_params.all().delete()

            for header in values["query_params"]:
                bulk_query_params.append(
                    HTTPQueryParam(
                        service=instance,
                        key=header["key"],
                        value=header["value"],
                    )
                )

            HTTPQueryParam.objects.bulk_create(bulk_query_params)

    def after_update(
        self,
        instance,
        values,
        changes: Dict[str, Tuple],
    ):
        return self.after_create(instance, values)

    def formula_generator(
        self, service: ServiceType
    ) -> Generator[str | Instance, str, None]:
        """Handles related fields"""

        yield from super().formula_generator(service)

        # Return form_data formulas
        for fdata in service.form_data.all():
            new_formula = yield JadawelFormulaObject.to_formula(fdata.value)
            if new_formula is not None:
                fdata.value = new_formula
                yield fdata

        # Return headers formulas
        for header in service.headers.all():
            new_formula = yield JadawelFormulaObject.to_formula(header.value)
            if new_formula is not None:
                header.value = new_formula
                yield header

        # Return headers formulas
        for query_param in service.query_params.all():
            new_formula = yield JadawelFormulaObject.to_formula(query_param.value)
            if new_formula is not None:
                query_param.value = new_formula
                yield query_param

    def extract_properties(
        self, service: Service, path: List[str], **kwargs
    ) -> List[str]:
        """Returns the first path element if any"""

        if path:
            return [path[0]]

        return []

    def serialize_property(
        self,
        service: CoreHTTPRequestService,
        prop_name: str,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        """
        Handles related fields.
        """

        if prop_name == "form_data":
            return [
                {
                    "key": m.key,
                    "value": m.value,
                }
                for m in service.form_data.all()
            ]

        if prop_name == "headers":
            return [
                {
                    "key": m.key,
                    "value": m.value,
                }
                for m in service.headers.all()
            ]

        if prop_name == "query_params":
            return [
                {
                    "key": m.key,
                    "value": m.value,
                }
                for m in service.query_params.all()
            ]

        return super().serialize_property(
            service, prop_name, files_zip=files_zip, storage=storage, cache=cache
        )

    def create_instance_from_serialized(
        self,
        serialized_values,
        id_mapping,
        files_zip=None,
        storage=None,
        cache=None,
        **kwargs,
    ):
        """
        Responsible for creating related data (headers, query params, form_data).
        """

        headers = serialized_values.pop("headers", [])
        query_params = serialized_values.pop("query_params", [])
        form_data = serialized_values.pop("form_data", [])

        service = super().create_instance_from_serialized(
            serialized_values,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
            **kwargs,
        )

        HTTPFormData.objects.bulk_create(
            [
                HTTPFormData(
                    **fdata,
                    service=service,
                )
                for fdata in form_data
            ]
        )

        HTTPHeader.objects.bulk_create(
            [
                HTTPHeader(
                    **header,
                    service=service,
                )
                for header in headers
            ]
        )

        HTTPQueryParam.objects.bulk_create(
            [
                HTTPQueryParam(
                    **query_param,
                    service=service,
                )
                for query_param in query_params
            ]
        )

        return service

    def enhance_queryset(self, queryset):
        return (
            super()
            .enhance_queryset(queryset)
            .prefetch_related("headers", "query_params", "form_data")
        )

    def get_schema_name(self, service: CoreHTTPRequestService) -> str:
        return f"HTTPRequest{service.id}Schema"

    def generate_schema(
        self,
        service: CoreHTTPRequestService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Generates the schema for the request response.
        """

        properties = {}

        if (allowed_fields is None or "body" in allowed_fields) and service.sample_data:
            schema_builder = SchemaBuilder()
            schema_builder.add_object(
                service.sample_data.get("data", {}).get("body", {})
            )
            schema = schema_builder.to_schema()

            properties |= {
                "body": schema
                | {
                    "title": "Body",
                }
            }

        if allowed_fields is None or "raw_body" in allowed_fields:
            properties.update(
                **{
                    "raw_body": {
                        "type": "string",
                        "title": "Raw body",
                    },
                },
            )

        if allowed_fields is None or "headers" in allowed_fields:
            schema = {}
            if service.sample_data:
                schema_builder = SchemaBuilder()
                schema_builder.add_object(
                    service.sample_data.get("data", {}).get("headers", {})
                )
                schema = schema_builder.to_schema()
                for key, property_schema in schema.get("properties", {}).items():
                    if key != key.lower():
                        property_schema["deprecated"] = True
                        property_schema["description"] = (
                            f"Deprecated: use the lowercase `{key.lower()}` key instead."
                        )

            properties.update(
                **{
                    "headers": {
                        "type": "object",
                        "properties": {
                            "Content-Type": {
                                "type": "string",
                                "description": "Deprecated: use the lowercase "
                                "`content-type` key instead.",
                                "deprecated": True,
                            },
                            "content-type": {
                                "type": "string",
                                "description": "The MIME type of the response body",
                            },
                            "Content-Length": {
                                "type": "number",
                                "description": "Deprecated: use the lowercase "
                                "`content-length` key instead.",
                                "deprecated": True,
                            },
                            "content-length": {
                                "type": "number",
                                "description": "The length of the response body in octets (8-bit bytes)",
                            },
                            "ETag": {
                                "type": "string",
                                "description": "Deprecated: use the lowercase `etag` key "
                                "instead.",
                                "deprecated": True,
                            },
                            "etag": {
                                "type": "string",
                                "description": "An identifier for a specific version of "
                                "a resource",
                            },
                        },
                        "title": "Headers",
                    }
                    | schema,
                },
            )

        if allowed_fields is None or "status_code" in allowed_fields:
            properties.update(
                **{
                    "status_code": {
                        "type": "number",
                        "title": "Status code",
                    },
                },
            )

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def formulas_to_resolve(
        self, service: CoreHTTPRequestService
    ) -> list[FormulaToResolve]:
        formulas = [
            FormulaToResolve(
                "body_content",
                service.body_content,
                ensure_string,
                'property "body_content"',
            ),
            FormulaToResolve("url", service.url, ensure_string, 'property "URL"'),
        ]

        for fdata in service.form_data.all():
            formulas.append(
                FormulaToResolve(
                    f"form_data_{fdata.id}",
                    fdata.value,
                    ensure_string,
                    f'form data "{fdata.key}"',
                ),
            )

        for header in service.headers.all():
            formulas.append(
                FormulaToResolve(
                    f"header_{header.id}",
                    header.value,
                    ensure_string,
                    f'header "{header.key}"',
                ),
            )

        for param in service.query_params.all():
            formulas.append(
                FormulaToResolve(
                    f"param_{param.id}",
                    param.value,
                    ensure_string,
                    f'query parameter "{param.key}"',
                ),
            )

        return formulas

    def dispatch_data(
        self,
        service: CoreHTTPRequestService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Any:
        """
        Sends the request to the endpoint using the given data.
        """

        body_content = resolved_values["body_content"]
        body_dict = {}

        if service.body_type == BODY_TYPE.JSON:  # JSON payload
            try:
                body_dict["json"] = json.loads(body_content) if body_content else None
            except json.JSONDecodeError as e:
                raise ServiceImproperlyConfiguredDispatchException(
                    "The body is not a valid JSON"
                ) from e
        elif service.body_type == BODY_TYPE.FORM:  # Form multipart payload
            body_dict["data"] = {
                f.key: resolved_values[f"form_data_{f.id}"]
                for f in service.form_data.all()
            }
        elif service.body_type == BODY_TYPE.RAW:  # Raw payload
            body_dict["data"] = body_content

        headers = {"user-agent": f"Jadawel/{JADAWEL_VERSION}/HTTPRequestService"} | {
            h.key: resolved_values[f"header_{h.id}"] for h in service.headers.all()
        }
        query_params = {
            q.key: resolved_values[f"param_{q.id}"] for q in service.query_params.all()
        }

        try:
            response = get_http_request_function()(
                method=service.http_method,
                url=resolved_values["url"],
                headers=headers,
                params=query_params,
                timeout=service.timeout,
                **body_dict,
            )

        except (UnacceptableAddressException, ConnectionError) as e:
            raise UnexpectedDispatchException(
                f"Invalid URL: {resolved_values['url']}"
            ) from e
        except (
            request_exceptions.ConnectionError,
            request_exceptions.Timeout,
            request_exceptions.ChunkedEncodingError,
        ) as e:
            raise RuntimeDispatchException(str(e)) from e
        except request_exceptions.RequestException as e:
            raise UnexpectedDispatchException(str(e)) from e
        except Exception as e:
            logger.exception("Error while dispatching HTTP request")
            raise UnexpectedDispatchException(f"Unknown error: {str(e)}") from e

        try:
            # Try to parse as JSON regardless of Content-Type. A misconfigured
            # API may return JSON but forget to set the content-type.
            response_body = response.json()
        except request_exceptions.JSONDecodeError:
            # Otherwise, fall back to text
            response_body = response.text

        # Preserve the original keys for existing formulas and add normalized
        # aliases so new formulas don't depend on the server's casing.
        response_headers = dict(response.headers.items())
        for key, value in tuple(response_headers.items()):
            response_headers.setdefault(key.lower(), value)

        data = {
            "raw_body": ensure_string(response_body, allow_empty=True),
            "body": response_body,
            "headers": response_headers,
            "status_code": response.status_code,
        }

        return {"data": data}

    def dispatch_transform(
        self,
        data: Any,
    ) -> DispatchResult:
        return DispatchResult(data=data["data"])


class CoreSMTPEmailServiceType(CoreServiceType):
    type = "smtp_email"
    model_class = CoreSMTPEmailService
    dispatch_types = [DispatchTypes.ACTION]
    integration_type = SMTPIntegrationType.type

    allowed_fields = [
        "integration_id",
        "use_instance_smtp_settings",
        "from_email",
        "from_name",
        "to_emails",
        "cc_emails",
        "bcc_emails",
        "subject",
        "body_type",
        "body",
    ]

    serializer_field_names = [
        "integration_id",
        "use_instance_smtp_settings",
        "instance_smtp_settings_enabled",
        "from_email",
        "from_name",
        "to_emails",
        "cc_emails",
        "bcc_emails",
        "subject",
        "body_type",
        "body",
    ]

    class SerializedDict(ServiceDict):
        use_instance_smtp_settings: bool
        from_email: str
        from_name: str
        to_emails: str
        cc_emails: str
        bcc_emails: str
        subject: str
        body_type: str
        body: str

    simple_formula_fields = [
        "from_email",
        "from_name",
        "to_emails",
        "cc_emails",
        "bcc_emails",
        "subject",
        "body",
    ]

    @property
    def serializer_field_overrides(self):
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            "use_instance_smtp_settings": serializers.BooleanField(
                required=False,
                default=self._instance_smtp_is_available(),
                help_text=CoreSMTPEmailService._meta.get_field(
                    "use_instance_smtp_settings"
                ).help_text,
            ),
            "integration_id": serializers.IntegerField(
                required=False,
                allow_null=True,
                help_text="The id of the SMTP integration.",
            ),
            "instance_smtp_settings_enabled": serializers.ReadOnlyField(
                help_text="Whether the instance SMTP configuration can be used and should be the default option in the UI.",
            ),
            "from_email": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("from_email").help_text,
            ),
            "from_name": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("from_name").help_text,
            ),
            "to_emails": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("to_emails").help_text,
            ),
            "cc_emails": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("cc_emails").help_text,
            ),
            "bcc_emails": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("bcc_emails").help_text,
            ),
            "subject": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("subject").help_text,
            ),
            "body_type": serializers.ChoiceField(
                choices=[
                    ("plain", "Plain Text"),
                    ("html", "HTML"),
                ],
                help_text=CoreSMTPEmailService._meta.get_field("body_type").help_text,
                required=False,
                default="plain",
            ),
            "body": FormulaSerializerField(
                help_text=CoreSMTPEmailService._meta.get_field("body").help_text,
            ),
        }

    def _instance_smtp_is_available(self) -> bool:
        return bool(
            settings.INTEGRATION_ALLOW_SMTP_SERVICE_TO_USE_INSTANCE_SETTINGS
            and getattr(settings, "EMAIL_HOST", "")
        )

    def _should_use_instance_smtp(self, service: CoreSMTPEmailService) -> bool:
        return bool(
            service.use_instance_smtp_settings and self._instance_smtp_is_available()
        )

    def requires_integration(self, service: CoreSMTPEmailService) -> bool:
        return not self._should_use_instance_smtp(service)

    def prepare_values(self, values, user: AbstractUser, instance=None):
        values = super().prepare_values(values, user, instance)

        use_instance_smtp_settings = (
            values.get(
                "use_instance_smtp_settings",
                instance.use_instance_smtp_settings if instance else True,
            )
            if self._instance_smtp_is_available()
            else False
        )

        if use_instance_smtp_settings:
            values["integration"] = None

        values["use_instance_smtp_settings"] = use_instance_smtp_settings

        return values

    def get_schema_name(self, service: CoreSMTPEmailService) -> str:
        return f"SMTPEmail{service.id}Schema"

    def generate_schema(
        self,
        service: CoreSMTPEmailService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        properties = {}

        if allowed_fields is None or "success" in allowed_fields:
            properties.update(
                **{
                    "success": {
                        "type": "boolean",
                        "title": "Success",
                        "description": "Whether the email was sent successfully",
                    },
                },
            )

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def formulas_to_resolve(
        self, service: CoreSMTPEmailService
    ) -> list[FormulaToResolve]:
        """
        Returns the formula to resolve for this service.
        """

        ensurers = {
            "to_emails": lambda v: [ensure_email(e) for e in ensure_array(v)],
            "cc_emails": lambda v: [ensure_email(e) for e in ensure_array(v)],
            "bcc_emails": lambda v: [ensure_email(e) for e in ensure_array(v)],
            "subject": ensure_string,
            "body": ensure_string,
        }

        if not self._should_use_instance_smtp(service):
            ensurers = {
                "from_email": ensure_email,
                "from_name": ensure_string,
                **ensurers,
            }

        formulas = []

        for key, ensurer in ensurers.items():
            formulas.append(
                FormulaToResolve(
                    key, getattr(service, key), ensurer, f'property "{key}"'
                )
            )

        return formulas

    def dispatch_data(
        self,
        service: CoreSMTPEmailService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Any:
        if not resolved_values["to_emails"]:
            raise InvalidContextContentDispatchException(
                "At least one recipient email is required"
            )

        to_emails = resolved_values["to_emails"]
        cc_emails = resolved_values["cc_emails"]
        bcc_emails = resolved_values["bcc_emails"]

        using_instance_smtp = self._should_use_instance_smtp(service)

        if using_instance_smtp:
            from_email = settings.DEFAULT_FROM_EMAIL
            connection = get_connection(
                backend=settings.CELERY_EMAIL_BACKEND,
            )
            smtp_host = settings.EMAIL_HOST
            smtp_port = settings.EMAIL_PORT
        else:
            if not service.integration_id:
                # This situation can happen if we have changed the
                # configuration variable in the meantime.
                raise ServiceImproperlyConfiguredDispatchException(
                    "Integration for this service is missing"
                )

            smtp_integration = service.integration.specific
            if not smtp_integration.host:
                # The email backend would use the server of the instance instead.
                raise ServiceImproperlyConfiguredDispatchException(
                    "The host of the SMTP integration is missing"
                )
            from_email = (
                f"{resolved_values['from_name']} <{resolved_values['from_email']}>"
                if resolved_values["from_name"]
                else resolved_values["from_email"]
            )
            connection = get_connection(
                backend=(
                    "jadawel.contrib.integrations.core.smtp.IntegrationEmailBackend"
                ),
                host=smtp_integration.host,
                port=smtp_integration.port,
                username=smtp_integration.username,
                password=smtp_integration.password,
                use_tls=smtp_integration.use_tls,
            )
            smtp_host = smtp_integration.host
            smtp_port = smtp_integration.port

        subject = resolved_values["subject"]

        body_content = resolved_values["body"]

        email = EmailMultiAlternatives(
            subject,
            body_content,
            from_email,
            to_emails,
            bcc=bcc_emails,
            cc=cc_emails,
            connection=connection,
        )

        email.content_subtype = service.body_type

        try:
            result = email.send()
            return {
                "data": {
                    "success": result,
                }
            }
        except SMTPNotSupportedError as e:
            raise ServiceImproperlyConfiguredDispatchException(
                "TLS not supported by server"
            ) from e
        except UnacceptableAddressException as e:
            raise ServiceImproperlyConfiguredDispatchException(
                f"The host {smtp_host}:{smtp_port} can't point to a private address"
            ) from e
        except socket.gaierror as e:
            raise RemoteUnreachableDispatchException(
                f"The host {smtp_host}:{smtp_port} could not be reached"
            ) from e
        except ConnectionRefusedError as e:
            raise RemoteUnreachableDispatchException(
                f"Connection refused by {smtp_host}:{smtp_port}"
            ) from e
        except SMTPAuthenticationError as e:
            raise ServiceImproperlyConfiguredDispatchException(
                "The username or password is incorrect"
            ) from e
        except SMTPConnectError as e:
            raise RuntimeDispatchException(
                "Unable to connect to the SMTP server"
            ) from e
        except (SMTPServerDisconnected, TimeoutError) as e:
            raise RuntimeDispatchException(f"Failed to send email: {str(e)}") from e
        except Exception as e:
            raise UnexpectedDispatchException(f"Failed to send email: {str(e)}") from e

    def dispatch_transform(
        self,
        data: Any,
    ) -> DispatchResult:
        return DispatchResult(data=data["data"])

    def export_prepared_values(self, instance: Service) -> dict[str, Any]:
        values = super().export_prepared_values(instance)

        values["integration_id"] = None

        if values.get("integration"):
            del values["integration"]
            values["integration_id"] = instance.integration_id

        return values


class CoreRouterServiceType(CoreServiceType):
    type = "router"
    model_class = CoreRouterService
    allowed_fields = ["default_edge_label"]
    dispatch_types = [DispatchTypes.ACTION]
    serializer_field_names = ["default_edge_label", "edges"]

    class SerializedDict(ServiceDict):
        edges: List[Dict]
        default_edge_label: str

    def enhance_queryset(self, queryset):
        return super().enhance_queryset(queryset).prefetch_related("edges")

    @property
    def serializer_field_overrides(self):
        from jadawel.contrib.integrations.api.core.serializers import (
            CoreRouterServiceEdgeSerializer,
        )

        return {
            **super().serializer_field_overrides,
            "edges": CoreRouterServiceEdgeSerializer(
                many=True,
                required=False,
                help_text="The edges associated with this service.",
            ),
        }

    def import_serialized(
        self,
        parent: Any,
        serialized_values: Dict[str, Any],
        id_mapping: Dict[str, Dict[str, str]],
        **kwargs,
    ):
        """
        Responsible for importing the router service and its edges.

        For each edge that we find, generate a new unique ID and store it in the
        `id_mapping` dictionary under the key "automation_edge_outputs".
        """

        for edge in serialized_values["edges"]:
            id_mapping["automation_edge_outputs"][edge["uid"]] = str(uuid.uuid4())

        return super().import_serialized(
            parent,
            serialized_values,
            id_mapping,
            **kwargs,
        )

    def create_instance_from_serialized(
        self,
        serialized_values,
        id_mapping,
        files_zip=None,
        storage=None,
        cache=None,
        **kwargs,
    ):
        """
        Responsible for creating the router service and its edges.
        """

        edges = serialized_values.pop("edges", [])
        service = super().create_instance_from_serialized(
            serialized_values,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
            **kwargs,
        )
        CoreRouterServiceEdge.objects.bulk_create(
            [
                CoreRouterServiceEdge(
                    service=service,
                    label=edge["label"],
                    condition=edge["condition"],
                    uid=id_mapping["automation_edge_outputs"][edge["uid"]],
                )
                for edge in edges
            ]
        )
        return service

    def serialize_property(
        self,
        service: CoreRouterService,
        prop_name: str,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        """
        Responsible for serializing the `edges` properties.

        :param service: The CoreRouterService service.
        :param prop_name: The property name we're serializing.
        :param files_zip: The zip file containing the files.
        :param storage: The storage to use for the files.
        :param cache: The cache to use for the files.
        """

        if prop_name == "edges":
            return [
                {
                    "label": e.label,
                    "uid": str(e.uid),
                    "condition": e.condition,
                }
                for e in service.edges.all()
            ]

        return super().serialize_property(
            service, prop_name, files_zip=files_zip, storage=storage, cache=cache
        )

    def formulas_to_resolve(self, service: CoreRouterService) -> list[FormulaToResolve]:
        """
        Returns the formula to resolve for this service.
        """

        return [
            FormulaToResolve(
                f"edge_{edge.uid}",
                edge.condition,
                lambda x: ensure_boolean(x, False),
                f'edge "{edge.label}" condition',
            )
            for edge in service.edges.all()
        ]

    def formula_generator(
        self, service: CoreRouterService
    ) -> Generator[str | Instance, str, None]:
        yield from super().formula_generator(service)

        for edge in service.edges.all():
            new_formula = yield edge.condition
            if new_formula is not None:
                edge.condition = new_formula
                yield edge

    def after_update(
        self,
        instance: CoreRouterService,
        values: Dict,
        changes: Dict[str, Tuple],
    ) -> None:
        """
        Responsible for updating router edges which have been PATCHED.

        :param instance: The service we want to manage edges for.
        :param values: A dictionary which may contain edges.
        :param changes: A dictionary containing all changes which were made to the
            service prior to `after_update` being called.
        """

        super().after_update(instance, values, changes)

        if "edges" in values:
            instance.edges.all().delete()
            CoreRouterServiceEdge.objects.bulk_create(
                [
                    CoreRouterServiceEdge(**edge, service=instance, order=index)
                    for index, edge in enumerate(values["edges"])
                ]
            )

    def get_schema_name(self, service: CoreRouterService) -> str:
        return f"CoreRouter{service.id}Schema"

    def export_prepared_values(self, instance: Service) -> dict[str, Any]:
        values = super().export_prepared_values(instance)
        values["edges"] = [
            {
                "label": edge.label,
                "condition": edge.condition,
                "uid": str(edge.uid),
            }
            for edge in instance.edges.all()
        ]
        return values

    def generate_schema(
        self,
        service: CoreRouterService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Generates the schema for the router service.

        :param service: The CoreRouterService instance to generate the schema for.
        :param allowed_fields: Optional list of fields to include in the schema.
        :return: A dictionary representing the schema.
        """

        properties = {}
        if allowed_fields is None or "edge" in allowed_fields:
            properties.update(
                **{
                    "edge": {
                        "title": _("Branch taken"),
                        "type": "object",
                        "properties": {
                            "label": {
                                "type": "string",
                                "title": _("Label"),
                                "description": _(
                                    "The label of the "
                                    "branch that matched the condition."
                                ),
                            },
                        },
                    }
                },
            )

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def dispatch_data(
        self,
        service: CoreRouterService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Dispatches the router service by evaluating the conditions of its edges
        and returning the first edge that matches the condition.

        If no conditions evaluate to true, it returns the last edge by default, which
        is always false.

        :param service: The CoreRouterService instance to dispatch.
        :param resolved_values: The resolved values from the service's formulas.
        :param dispatch_context: The context in which the service is being dispatched.
        :return: A dictionary containing the data of the first matching edge.
        """

        for edge in service.edges.all():
            condition_result = resolved_values[f"edge_{edge.uid}"]
            if condition_result:
                return {
                    "output_uid": str(edge.uid),
                    "data": {"edge": {"label": edge.label}},
                }

        return {
            "output_uid": "",
            "data": {"edge": {"label": service.default_edge_label}},
        }

    def dispatch_transform(
        self,
        data: Any,
    ) -> DispatchResult:
        return DispatchResult(output_uid=data["output_uid"], data=data["data"])

    def get_sample_data(self, service, dispatch_context):
        """
        If a specific output is forced it means that we need to simulate that
        we traversed this specific output. Let's return the related result.
        """

        if (
            dispatch_context.force_outputs is not None
            and service.id in dispatch_context.force_outputs
        ):
            if dispatch_context.force_outputs[service.id]:
                edge = service.edges.get(uid=dispatch_context.force_outputs[service.id])
                return {
                    "output_uid": str(edge.uid),
                    "data": {"edge": {"label": edge.label}},
                }
            else:
                return {
                    "output_uid": "",
                    "data": {"edge": {"label": service.default_edge_label}},
                }

        return super().get_sample_data(service, dispatch_context)

    def get_edges(self, service):
        return {str(e.uid): {"label": e.label} for e in service.edges.all()} | {
            "": {"label": service.default_edge_label}
        }


class CorePeriodicServiceType(TriggerServiceTypeMixin, CoreServiceType):
    type = "periodic"
    model_class = CorePeriodicService

    allowed_fields = [
        "interval",
        "minute",
        "hour",
        "day_of_week",
        "day_of_month",
    ]

    serializer_field_names = [
        "interval",
        "minute",
        "hour",
        "day_of_week",
        "day_of_month",
        "next_run_at",
    ]

    serializer_field_overrides = {
        "interval": serializers.ChoiceField(
            choices=PERIODIC_INTERVAL_CHOICES,
            help_text=CorePeriodicService._meta.get_field("interval").help_text,
        ),
        "minute": serializers.IntegerField(
            min_value=0,
            max_value=59,
            required=False,
            allow_null=True,
            help_text=CorePeriodicService._meta.get_field("minute").help_text,
        ),
        "hour": serializers.IntegerField(
            min_value=0,
            max_value=23,
            required=False,
            allow_null=True,
            help_text=CorePeriodicService._meta.get_field("hour").help_text,
        ),
        "day_of_week": serializers.IntegerField(
            min_value=0,
            max_value=6,
            required=False,
            allow_null=True,
            help_text=CorePeriodicService._meta.get_field("day_of_week").help_text,
        ),
        "day_of_month": serializers.IntegerField(
            min_value=1,
            max_value=31,
            required=False,
            allow_null=True,
            help_text=CorePeriodicService._meta.get_field("day_of_month").help_text,
        ),
    }

    def __init__(self):
        super().__init__()
        self._cancel_periodic_task = lambda: None

    class SerializedDict(ServiceDict):
        interval: str
        minute: int
        hour: int
        day_of_week: int
        day_of_month: int
        next_run_at: datetime

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: Optional[CorePeriodicService] = None,
    ) -> Dict[str, Any]:
        """
        Responsible for preparing and validating the periodic service values.
        If the `interval` is set to `MINUTE`, it ensures that the `minute` value
        is greater than or equal to the minimum allowed value defined in the settings.

        :param values: The values to prepare.
        :param user: The user creating or updating the service.
        :param instance: The existing service instance, if updating.
        :return: The prepared values.
        """

        minute = values.get("minute", None)
        if values.get("interval") == PERIODIC_INTERVAL_MINUTE and minute is not None:
            if minute < settings.INTEGRATIONS_PERIODIC_MINUTE_MIN:
                raise AutomationNodeMisconfiguredService(
                    "The `minute` value must be greater "
                    f"or equal to {settings.INTEGRATIONS_PERIODIC_MINUTE_MIN}."
                )

        return super().prepare_values(values, user, instance)

    def can_immediately_be_tested(self, service):
        return True

    def _setup_periodic_task(self, sender, **kwargs):
        """
        Responsible for adding the periodic task to call due periodic services.

        :param sender: The sender of the signal.
        """

        from jadawel.contrib.integrations.tasks import (
            call_periodic_services_that_are_due,
        )

        sender.add_periodic_task(
            settings.INTEGRATIONS_PERIODIC_TASK_CRONTAB,
            call_periodic_services_that_are_due.s(),
            name="periodic-service-type-task",
        )

        self._cancel_periodic_task = lambda: sender.control.revoke(
            "periodic-service-type-task", terminate=True
        )

    def start_listening(self, on_event: Callable):
        super().start_listening(on_event)
        celery_app.on_after_finalize.connect(self._setup_periodic_task)

    def stop_listening(self):
        super().stop_listening()
        self._cancel_periodic_task()

    def _get_dispatch_payload(self, service: CorePeriodicService) -> Dict[str, str]:
        return {
            "triggered_at": service.last_periodic_run.isoformat(),
            "next_run_at": service.next_run_at.isoformat(),
        }

    def _get_simulation_payload(self, service: CorePeriodicService) -> Dict[str, str]:
        now = timezone.now().replace(second=0, microsecond=0)
        next_run = calculate_next_periodic_run(
            interval=service.interval,
            minute=service.minute,
            hour=service.hour,
            day_of_week=service.day_of_week,
            day_of_month=service.day_of_month,
            from_time=now,
        )
        return {
            "triggered_at": now.isoformat(),
            "next_run_at": next_run.isoformat(),
        }

    def dispatch_data(
        self,
        service: CorePeriodicService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Dict[str, str]:
        """
        Responsible for dispatching a single periodic service. In practice we
        dispatch all periodic services that are due in one go so this method just
        calls `dispatch_all` with a list containing the single service.

        :param service: The CorePeriodicService instance to dispatch.
        :param resolved_values: The resolved values from the service's formulas.
        :param dispatch_context: The context in which the service is being dispatched.
        """

        if dispatch_context.event_payload is not None:
            return dispatch_context.event_payload

        return self._get_simulation_payload(service)

    def get_periodic_services_that_are_due(
        self, current: datetime = None
    ) -> QuerySet[CorePeriodicService]:
        """
        Responsible for fetching all periodic services which are due to be run at the
        given time. It also locks these services to prevent multiple workers from
        dispatching the same service.

        :param current: The current time to compare the `next_run_at` field to.
            If not provided, it will default to the current time.
        :return: A queryset of `CorePeriodicService` instances which are due to be run.
        """

        # If we haven't been given the current time, get it.
        current = current or timezone.now()

        return (
            CorePeriodicService.objects.filter(
                Q(next_run_at__lte=current.replace(second=0, microsecond=0))
                | Q(next_run_at__isnull=True)
            )
            .select_for_update(
                of=("self",),
                skip_locked=True,
            )
            .using(router.db_for_write(CorePeriodicService))
            .order_by("id")
        )

    def call_periodic_services_that_are_due(self):
        """
        Responsible for finding all periodic services that are due. This will likely
        result in services which are due, but not dispatchable, it is up to the parent
        instance (e.g. automation trigger) to determine if the due service is *also*
        dispatchable (e.g. a trigger wants to know if the workflow is published).

        Only services which were dispatched will be included in the bulk-update, where
        the two date fields are refreshed for their next run.
        """

        # Truncate to minute precision for consistent comparisons
        now = timezone.now().replace(second=0, microsecond=0)

        # Determine which services are due to be run. This is not an exhaustive list,
        # it's possible only a subset of these will actually be dispatched.
        periodic_services_due = self.get_periodic_services_that_are_due(now)

        # This list will contain the definitive list of services that were marked
        # for dispatching by the parent, and which we will update the `next_run_at` and
        # `last_periodic_run` fields for.
        periodic_services_dispatched = []

        def _get_service_payload(
            dispatched_service: CorePeriodicService,
        ) -> Dict[str, str]:
            """
            Responsible for returning this service's specific payload,
            and also creating a list of our due services which were *also*
            deemed to be dispatchable by the parent.

            :param dispatched_service: The service which will be dispatched.
            :return: The payload to dispatch for this service.
            """

            # Calculate next run from the current `next_run_at` (not from 'now').
            # This prevents drift even if the service runs late.
            # If the service ran *very* late (e.g. it was scheduled, but the server
            # was down, and we didn't run any services), keep advancing until we get
            # a future time. For example:
            # - A service is scheduled to run every minute.
            #   The next run is scheduled for 10:00:00.
            # - The server is down, and we only restart it at 10:05:00.
            # - When we restart, we run the service (as 10:00:00 <= 10:05:00).
            # - The next run would technically be scheduled for 10:01:00, but that time
            #   is also in the past. So we keep advancing until we find a future time
            #  (10:06:00 in this case).
            # An imported service can hold any date, so it isn't followed one run at a
            # time from further back than a day.
            next_run = max(
                dispatched_service.next_run_at or now, now - timedelta(days=1)
            )
            try:
                while next_run <= now:
                    next_run = calculate_next_periodic_run(
                        interval=dispatched_service.interval,
                        minute=dispatched_service.minute,
                        hour=dispatched_service.hour,
                        day_of_week=dispatched_service.day_of_week,
                        day_of_month=dispatched_service.day_of_month,
                        from_time=next_run,
                    )
            except Exception:
                # An imported service can hold an hour like 99. It never runs, so it's
                # tried again tomorrow instead of every minute.
                dispatched_service.next_run_at = now + timedelta(days=1)
                periodic_services_dispatched.append(dispatched_service)
                raise

            dispatched_service.next_run_at = next_run
            dispatched_service.last_periodic_run = now

            periodic_services_dispatched.append(dispatched_service)
            return self._get_dispatch_payload(dispatched_service)

        # Every service that is due is called in the same transaction, so a workflow
        # that fails to start is isolated rather than rolling back all the others
        # with it.
        self.on_event(
            periodic_services_due,
            _get_service_payload,
            isolate_failures=True,
        )

        if periodic_services_dispatched:
            CorePeriodicService.objects.bulk_update(
                periodic_services_dispatched, ["next_run_at", "last_periodic_run"]
            )

    def get_schema_name(self, service: CorePeriodicService) -> str:
        return f"Periodic{service.id}Schema"

    def generate_schema(
        self,
        service: CorePeriodicService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": {
                "triggered_at": {
                    "type": "string",
                    "title": _("Previous scheduled run"),
                },
                "next_run_at": {
                    "type": "string",
                    "title": _("Next scheduled run"),
                },
            },
        }


class CoreResponseServiceType(CoreServiceType):
    type = "response"
    model_class = CoreResponseService
    dispatch_types = [DispatchTypes.ACTION]

    allowed_fields = [
        "status_code",
        "body_type",
        "body",
    ]

    serializer_field_names = [
        "status_code",
        "body_type",
        "body",
        "headers",
    ]

    request_serializer_field_names = [
        "status_code",
        "body_type",
        "body",
        "headers",
    ]

    class SerializedDict(ServiceDict):
        status_code: JadawelFormulaObject
        body_type: str
        body: JadawelFormulaObject
        headers: List[Dict[str, str | JadawelFormulaObject]]

    simple_formula_fields = ["status_code", "body"]
    sensitive_fields = ["headers"]

    @property
    def serializer_field_overrides(self):
        from jadawel.contrib.integrations.core.api.serializers import (
            CoreResponseHeaderSerializer,
        )
        from jadawel.core.formula.serializers import FormulaSerializerField

        status_code_field = FormulaSerializerField(
            required=False,
            help_text=CoreResponseService._meta.get_field("status_code").help_text,
        )
        status_code_field.default = JadawelFormulaObject.create(
            "204", mode=JADAWEL_FORMULA_MODE_RAW
        )

        return {
            "status_code": status_code_field,
            "body_type": serializers.ChoiceField(
                choices=RESPONSE_BODY_TYPE.choices,
                required=False,
                default=RESPONSE_BODY_TYPE.EMPTY,
                help_text=CoreResponseService._meta.get_field("body_type").help_text,
            ),
            "body": FormulaSerializerField(
                required=False,
                default="",
                help_text=CoreResponseService._meta.get_field("body").help_text,
            ),
            "headers": CoreResponseHeaderSerializer(
                many=True,
                required=False,
                help_text="The headers for the response.",
            ),
        }

    def after_create(
        self,
        instance: CoreResponseService,
        values: Dict,
    ):
        if "headers" in values:
            instance.headers.all().delete()
            CoreResponseHeader.objects.bulk_create(
                [
                    CoreResponseHeader(
                        service=instance,
                        key=header["key"],
                        value=header["value"],
                    )
                    for header in values["headers"]
                ]
            )

    def after_update(
        self,
        instance,
        values,
        changes: Dict[str, Tuple],
    ):
        return self.after_create(instance, values)

    def formula_generator(
        self, service: CoreResponseService
    ) -> Generator[str | Instance, str, None]:
        yield from super().formula_generator(service)

        for header in service.headers.all():
            new_formula = yield JadawelFormulaObject.to_formula(header.value)
            if new_formula is not None:
                header.value = new_formula
                yield header

    def serialize_property(
        self,
        service: CoreResponseService,
        prop_name: str,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        if prop_name == "headers":
            return [
                {
                    "key": header.key,
                    "value": header.value,
                }
                for header in service.headers.all()
            ]

        return super().serialize_property(
            service, prop_name, files_zip=files_zip, storage=storage, cache=cache
        )

    def create_instance_from_serialized(
        self,
        serialized_values,
        id_mapping,
        files_zip=None,
        storage=None,
        cache=None,
        **kwargs,
    ):
        headers = serialized_values.pop("headers", [])

        service = super().create_instance_from_serialized(
            serialized_values,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
            **kwargs,
        )

        CoreResponseHeader.objects.bulk_create(
            [
                CoreResponseHeader(
                    **header,
                    service=service,
                )
                for header in headers
            ]
        )

        return service

    def enhance_queryset(self, queryset):
        return super().enhance_queryset(queryset).prefetch_related("headers")

    def formulas_to_resolve(
        self, service: CoreResponseService
    ) -> list[FormulaToResolve]:
        formulas = []

        formulas.append(
            FormulaToResolve(
                "status_code",
                service.status_code,
                ensure_http_status_code,
                "'status_code' property",
            )
        )

        if service.body_type != RESPONSE_BODY_TYPE.EMPTY:
            body_ensurer = ensure_string
            if (
                service.body_type == RESPONSE_BODY_TYPE.JSON
                and service.body.get("mode") != JADAWEL_FORMULA_MODE_ADVANCED
            ):
                body_ensurer = partial(ensure_deserialized_json, strict=True)
            elif service.body_type == RESPONSE_BODY_TYPE.JSON:
                body_ensurer = ensure_json_serializable
            formulas.append(
                FormulaToResolve(
                    "body",
                    service.body,
                    body_ensurer,
                    "'body' property",
                )
            )

        formulas.extend(
            FormulaToResolve(
                f"header_{header.id}",
                header.value,
                ensure_http_header_value,
                f"'{header.key}' header",
            )
            for header in service.headers.all()
        )

        return formulas

    def should_resolve_service_formula(
        self,
        service: CoreResponseService,
        formula: FormulaToResolve,
        resolved_values: Dict[str, Any],
    ) -> bool:
        return not (formula.key == "body" and resolved_values.get("status_code") == 204)

    def _normalize_response_body(
        self,
        body_type: str,
        resolved_values: Dict[str, Any],
    ) -> Any:
        if body_type == RESPONSE_BODY_TYPE.EMPTY:
            return None
        if body_type == RESPONSE_BODY_TYPE.TEXT:
            return ensure_string(resolved_values.get("body"), allow_empty=True)
        return resolved_values.get("body")

    def dispatch_data(
        self,
        service: CoreResponseService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Any:
        from jadawel.contrib.automation.history.models import (
            AutomationWorkflowHistoryResponse,
        )

        workflow_history = getattr(dispatch_context, "history", None)
        if workflow_history is None:
            raise ServiceImproperlyConfiguredDispatchException(
                "Response services can only be dispatched from automation workflows."
            )

        source_node = getattr(service, "automation_workflow_node", None)
        headers = {
            header.key: resolved_values[f"header_{header.id}"]
            for header in service.headers.all()
            if header.key
        }
        status_code = resolved_values["status_code"]
        body_type = (
            RESPONSE_BODY_TYPE.EMPTY if status_code == 204 else service.body_type
        )
        body = self._normalize_response_body(body_type, resolved_values)

        try:
            with transaction.atomic():
                AutomationWorkflowHistoryResponse.objects.create(
                    workflow_history=workflow_history,
                    status_code=status_code,
                    headers=headers,
                    body=body,
                    body_type=body_type,
                    source_node=source_node,
                    is_default=False,
                )
                created = True
        except IntegrityError:
            created = False

        return {
            "data": {
                "response_written": created,
                "ignored": not created,
                "status_code": status_code,
                "headers": headers,
                "body": body,
                "body_type": body_type,
            }
        }

    def dispatch_transform(
        self,
        data: Any,
    ) -> DispatchResult:
        return DispatchResult(data=data["data"])


def _exclude_test_run_copies(queryset: QuerySet) -> QuerySet:
    """
    Leaves out the trigger services of a test run's copy of an automation workflow. A
    copy shares the address of the live version and is newer, so it would otherwise
    receive the real events of that address, which it never starts a run for.

    :param queryset: The trigger services to filter.
    :return: The trigger services, without those of test run copies.
    """

    from jadawel.contrib.automation.workflows.constants import WorkflowState

    return queryset.exclude(
        automation_workflow_node__workflow__state=WorkflowState.TEST_CLONE
    )


class CoreHTTPTriggerServiceType(TriggerServiceTypeMixin, ServiceType):
    type = "http_trigger"
    model_class = CoreHTTPTriggerService

    # The uid is deliberately not writable: the newest public service with a uid
    # receives that URL's requests, so a client-chosen uid could take over the
    # webhook of another workspace.
    allowed_fields = [
        "exclude_get",
        "is_public",
        "wait_for_response",
        "response_timeout_seconds",
    ]
    serializer_field_names = [
        "uid",
        "exclude_get",
        "is_public",
        "wait_for_response",
        "response_timeout_seconds",
    ]
    request_serializer_field_names = [
        "exclude_get",
        "wait_for_response",
        "response_timeout_seconds",
    ]
    # Anyone who knows the uid can call the webhook of the exported trigger.
    sensitive_fields = ["uid"]

    class SerializedDict(ServiceDict):
        uid: str
        exclude_get: bool
        is_public: bool
        wait_for_response: bool
        response_timeout_seconds: int

    @property
    def serializer_field_overrides(self):
        return {
            "response_timeout_seconds": serializers.IntegerField(
                required=False,
                min_value=1,
                max_value=settings.AUTOMATION_WORKFLOW_RESPONSE_TIMEOUT_MAX_SECONDS,
                default=10,
                help_text=CoreHTTPTriggerService._meta.get_field(
                    "response_timeout_seconds"
                ).help_text,
            ),
            "wait_for_response": serializers.BooleanField(
                required=False,
                default=False,
                help_text=CoreHTTPTriggerService._meta.get_field(
                    "wait_for_response"
                ).help_text,
            ),
        }

    def get_api_urls(self) -> List[path]:
        return [
            path(
                r"webhooks/<uuid:webhook_uid>/",
                CoreHTTPTriggerView.as_view(),
                name="http_trigger",
            ),
        ]

    def serialize_property(
        self,
        service: CoreHTTPTriggerService,
        prop_name: str,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        """
        Responsible for serializing the trigger's properties.

        :param service: The CoreHTTPTriggerService service.
        :param prop_name: The property name we're serializing.
        :param files_zip: The zip file containing the files.
        :param storage: The storage to use for the files.
        :param cache: The cache to use for the files.
        """

        if prop_name == "uid":
            return str(service.uid)

        return super().serialize_property(
            service, prop_name, files_zip=files_zip, storage=storage, cache=cache
        )

    def process_webhook_request(
        self, webhook_uid: uuid.uuid4, request_data: Dict[str, Any], simulate: bool
    ) -> tuple[CoreHTTPTriggerService, Optional["AutomationWorkflowHistory"]]:
        """
        Finds a CoreHTTPTriggerService instance by its webhook UUID and calls
        the on_event handler to process it.

        :param webhook_uid: The UUID of the service.
        :param request_data: A dict containing the parsed headers, body, etc
            of the webhook request.
        :param simulate: True if the request was for testing the webhook
            service, otherwise False. If False, tries to get the published
            version of the service.
        :raises CoreHTTPTriggerServiceDoesNotExist: When the webhook_uid
            isn't valid.
        :raises CoreHTTPTriggerServiceMethodNotAllowed: When the http
            method isn't allowed for this service.
        """

        # When the service is published, the previous published service may
        # be kept (e.g. see `AutomationWorkflowHandler::publish()`). Since the
        # uid is the same between the two, a filter is necessary to fetch only
        # the latest published service.
        service = (
            _exclude_test_run_copies(
                self.model_class.objects.filter(uid=webhook_uid, is_public=not simulate)
            )
            .order_by("-id")
            .first()
        )

        if not service:
            raise CoreHTTPTriggerServiceDoesNotExist(uid=webhook_uid)

        if request_data["method"] == "GET" and service.exclude_get:
            raise CoreHTTPTriggerServiceMethodNotAllowed()

        with transaction.atomic():
            histories = self.on_event([service], request_data)
        history = histories[0] if histories else None
        return service, history

    def generate_schema(
        self,
        service: CoreHTTPTriggerService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        properties = {}

        if (allowed_fields is None or "body" in allowed_fields) and service.sample_data:
            schema_builder = SchemaBuilder()
            schema_builder.add_object(
                service.sample_data.get("data", {}).get("body", {})
            )
            schema = schema_builder.to_schema()

            properties |= {
                "body": schema
                | {
                    "title": "Body",
                }
            }

        if allowed_fields is None or "raw_body" in allowed_fields:
            properties |= {
                "raw_body": {
                    "type": "string",
                    "title": "Raw body",
                },
            }

        if (
            allowed_fields is None or "query_params" in allowed_fields
        ) and service.sample_data:
            schema_builder = SchemaBuilder()
            schema_builder.add_object(
                service.sample_data.get("data", {}).get("query_params", {})
            )
            schema = schema_builder.to_schema()

            properties |= {
                "query_params": schema
                | {
                    "title": "Query parameters",
                }
            }

        if allowed_fields is None or "headers" in allowed_fields:
            schema = {}
            if service.sample_data:
                schema_builder = SchemaBuilder()
                schema_builder.add_object(
                    service.sample_data.get("data", {}).get("headers", {})
                )
                schema = schema_builder.to_schema()

            properties.update(
                **{
                    "headers": {
                        "type": "object",
                        "properties": {
                            "Content-Type": {
                                "type": "string",
                                "description": "The MIME type of the request body",
                            },
                            "Content-Length": {
                                "type": "number",
                                "description": "The length of the request body in octets (8-bit bytes)",
                            },
                            "ETag": {
                                "type": "string",
                                "description": "An identifier for a specific version of "
                                "a resource",
                            },
                        },
                        "title": "Headers",
                    }
                    | schema,
                },
            )

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def import_serialized(
        self,
        parent: Any,
        serialized_values: Dict[str, Any],
        id_mapping: Dict[str, Dict[str, str]],
        import_export_config: Optional[ImportExportConfig] = None,
        **kwargs,
    ):
        """
        Publishing keeps the uid, so the published URL is the one shown next to
        the draft. Every other import (duplicating, installing a template,
        importing an exported application) gets its own uid, since the newest
        public service with a uid receives that URL's requests.
        """

        is_publishing = bool(
            import_export_config and import_export_config.is_publishing
        )
        serialized_values = {**serialized_values, "is_public": is_publishing}
        if not is_publishing:
            serialized_values["uid"] = str(uuid.uuid4())

        return super().import_serialized(
            parent,
            serialized_values,
            id_mapping,
            import_export_config=import_export_config,
            **kwargs,
        )


class CoreInboundEmailTriggerServiceType(TriggerServiceTypeMixin, ServiceType):
    type = "email_trigger"
    model_class = CoreInboundEmailTriggerService

    # The token is deliberately not part of the request serializer fields: a
    # client-chosen token could collide with another workspace's address. It
    # can only be regenerated via the `regenerate_token` flag.
    allowed_fields = ["token", "is_public"]
    sensitive_fields = ["token"]
    serializer_field_names = [
        "token",
        "email_address",
        "test_email_address",
        "max_message_size_mb",
        "is_public",
    ]
    serializer_field_overrides = {
        "email_address": serializers.CharField(
            read_only=True,
            allow_null=True,
            help_text="The generated inbound email address of this trigger, or "
            "null when the instance has no inbound email domain configured.",
        ),
        "test_email_address": serializers.CharField(
            read_only=True,
            allow_null=True,
            help_text="The `test-` prefixed inbound email address that starts a "
            "test run of the draft workflow instead of the published one, or "
            "null when the instance has no inbound email domain configured.",
        ),
        "max_message_size_mb": serializers.IntegerField(
            read_only=True,
            help_text="The largest email, in MB, the inbound mail server of this "
            "instance accepts. Larger emails are refused during delivery.",
        ),
    }
    request_serializer_field_names = ["regenerate_token"]
    request_serializer_field_overrides = {
        "regenerate_token": serializers.BooleanField(
            write_only=True,
            required=False,
            help_text="When true, a new inbound email address is generated for "
            "this trigger.",
        ),
    }

    class SerializedDict(ServiceDict):
        token: str
        is_public: bool

    def get_api_urls(self) -> List[path]:
        return [
            path(
                r"inbound-email/",
                CoreInboundEmailWebhookView.as_view(),
                name="inbound_email",
            ),
        ]

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: Optional[CoreInboundEmailTriggerService] = None,
    ) -> Dict[str, Any]:
        if values.pop("regenerate_token", False):
            values["token"] = generate_inbound_email_token()

        return super().prepare_values(values, user, instance)

    def process_inbound_email(
        self, token: str, email: InboundEmail, simulate: bool = False
    ) -> None:
        """
        Finds the CoreInboundEmailTriggerService matching the provided token and
        calls the on_event handler for it with the email payload. The email is
        passed through as-is; the trigger doesn't care which provider sent or
        forwarded it.

        The draft and the published version of a service share the same token,
        so `simulate` decides which one is targeted, exactly like the HTTP
        trigger's `?test=true`: the `test-` prefixed address reaches the draft,
        the bare one the published version.

        :param token: The token extracted from the recipient address.
        :param email: The normalized inbound email.
        :param simulate: True when the message was sent to the `test-` address,
            targeting the draft version of the service; False targets the
            published version.
        :raises CoreInboundEmailTriggerServiceDoesNotExist: When the token doesn't
            match a service of the requested version.
        """

        # When the service is published, the previous published service may be
        # kept (e.g. see `AutomationWorkflowHandler::publish()`). Since the
        # token is the same between the two, only the latest one is used.
        service = (
            _exclude_test_run_copies(
                self.model_class.objects.filter(token=token, is_public=not simulate)
            )
            .order_by("-id")
            .first()
        )

        if not service:
            raise CoreInboundEmailTriggerServiceDoesNotExist(token)

        payload = email.to_payload()
        self.on_event([service], lambda service: payload)

    def dispatch_data(
        self,
        service: CoreInboundEmailTriggerService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ):
        # When the trigger is simulated before any real email arrived, there
        # is no event payload, so a sample email is returned instead.
        if dispatch_context.event_payload is None:
            return self._get_sample_payload(service)

        return super().dispatch_data(service, resolved_values, dispatch_context)

    def _get_sample_payload(
        self, service: CoreInboundEmailTriggerService
    ) -> Dict[str, Any]:
        return InboundEmail(
            from_=InboundEmailAddress(
                name="Sample sender", address="sender@example.com"
            ),
            to=[InboundEmailAddress(address=service.email_address or "")],
            rcpt_to=service.email_address or "",
            subject="Sample email subject",
            body_text="This is a sample email body.",
            body_html="<p>This is a sample email body.</p>",
            message_id="<sample@example.com>",
            received_at=timezone.now().isoformat(),
        ).to_payload()

    def get_schema_name(self, service: CoreInboundEmailTriggerService) -> str:
        return f"EmailTrigger{service.id}Schema"

    def generate_schema(
        self,
        service: CoreInboundEmailTriggerService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        email_address_schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "title": _("Name")},
                "address": {"type": "string", "title": _("Address")},
            },
        }

        properties = {
            "from": {**email_address_schema, "title": _("From")},
            "to": {
                "type": "array",
                "title": _("To"),
                "items": email_address_schema,
            },
            "cc": {
                "type": "array",
                "title": _("Cc"),
                "items": email_address_schema,
            },
            "reply_to": {
                "type": "array",
                "title": _("Reply to"),
                "items": email_address_schema,
            },
            "rcpt_to": {"type": "string", "title": _("Recipient")},
            "recipient_tag": {"type": "string", "title": _("Recipient tag")},
            "subject": {"type": "string", "title": _("Subject")},
            "body_text": {"type": "string", "title": _("Body (text)")},
            "body_html": {"type": "string", "title": _("Body (HTML)")},
            "body_text_truncated": {
                "type": "boolean",
                "title": _("Body (text) truncated"),
            },
            "body_html_truncated": {
                "type": "boolean",
                "title": _("Body (HTML) truncated"),
            },
            "message_id": {"type": "string", "title": _("Message ID")},
            "in_reply_to": {"type": "string", "title": _("In reply to")},
            "received_at": {"type": "string", "title": _("Received at")},
            "attachments": {
                "type": "array",
                "title": _("Attachments"),
                "items": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string", "title": _("Filename")},
                        "content_type": {
                            "type": "string",
                            "title": _("Content type"),
                        },
                        "size": {"type": "number", "title": _("Size")},
                    },
                },
            },
            "sender_validated": {
                "type": "boolean",
                "title": _("Sender validated"),
            },
            "dkim_verified_domains": {
                "type": "array",
                "title": _("DKIM verified domains"),
                "items": {"type": "string"},
            },
            "remote_ip": {"type": "string", "title": _("Remote IP")},
        }

        if allowed_fields is not None:
            properties = {
                key: value for key, value in properties.items() if key in allowed_fields
            }

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def import_serialized(
        self,
        parent: Any,
        serialized_values: Dict[str, Any],
        id_mapping: Dict[str, Dict[str, str]],
        import_export_config: Optional[ImportExportConfig] = None,
        **kwargs,
    ):
        """
        Handle the is_public field during import based on publishing context.
        """

        if import_export_config:
            if import_export_config.is_publishing:
                # Publishing must keep the token so the published address is
                # the one shown next to the draft.
                serialized_values["is_public"] = True
            else:
                # Every other import (duplicating, installing a template,
                # importing an exported application) gets a new address. The
                # token is the address's only secret: keeping it would let an
                # import of someone's export take over their trigger's mail,
                # since the newest published service with a token wins.
                serialized_values["token"] = generate_inbound_email_token()

        return super().import_serialized(
            parent,
            serialized_values,
            id_mapping,
            import_export_config=import_export_config,
            **kwargs,
        )


class CoreGotoServiceType(CoreServiceType):
    """
    Decides whether to go to another service. What owns the services, like a workflow,
    checks that destination and goes there.
    """

    type = "goto"
    model_class = CoreGotoService
    dispatch_types = [DispatchTypes.ACTION]

    allowed_fields = ["condition", "destination_service_id"]
    serializer_field_names = ["condition", "destination_service_id"]
    simple_formula_fields = ["condition"]

    # The destinations of the services of an import, which can only be set once all of
    # them were imported.
    PENDING_DESTINATIONS = "goto_destination_services"

    class SerializedDict(ServiceDict):
        condition: str
        destination_service_id: int

    @property
    def serializer_field_overrides(self):
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            "condition": FormulaSerializerField(
                help_text=CoreGotoService._meta.get_field("condition").help_text,
                required=False,
            ),
            "destination_service_id": serializers.IntegerField(
                help_text=CoreGotoService._meta.get_field(
                    "destination_service"
                ).help_text,
                required=False,
                allow_null=True,
            ),
        }

    def create_instance_from_serialized(
        self, serialized_values, id_mapping, *args, **kwargs
    ):
        destination_id = serialized_values.pop("destination_service_id", None)
        service = super().create_instance_from_serialized(
            serialized_values, id_mapping, *args, **kwargs
        )
        if destination_id is not None:
            pending = id_mapping.setdefault(self.PENDING_DESTINATIONS, {})
            pending[service.id] = destination_id
        return service

    def get_schema_name(self, service: CoreGotoService) -> str:
        return f"Goto{service.id}Schema"

    def generate_schema(
        self,
        service: CoreGotoService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        properties = {"went_back": {"type": "boolean", "title": _("Went back")}}
        if allowed_fields is not None:
            properties = {k: v for k, v in properties.items() if k in allowed_fields}

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def formulas_to_resolve(self, service: CoreGotoService) -> list[FormulaToResolve]:
        if not self._has_condition(service):
            return []

        return [
            FormulaToResolve(
                "condition",
                service.condition,
                lambda value: ensure_boolean(value, False),
                'property "condition"',
            )
        ]

    def _has_condition(self, service: CoreGotoService) -> bool:
        condition = JadawelFormulaObject.to_formula(service.condition)
        return bool(condition["formula"].strip())

    def dispatch_data(
        self,
        service: CoreGotoService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> DispatchResult:
        if not resolved_values.get("condition", True):
            return DispatchResult(data={"went_back": False})

        if service.destination_service_id is None:
            raise ServiceImproperlyConfiguredDispatchException(
                run_message(
                    "goto_not_chosen",
                    "The step to go back to is not chosen, or it was deleted.",
                )
            )

        return DispatchResult(
            data={"went_back": True},
            destination_service_id=service.destination_service_id,
        )

    def dispatch_transform(self, data: DispatchResult) -> DispatchResult:
        return data


class CoreStartWorkflowServiceType(CoreServiceType):
    """
    Starts another workflow of the same workspace, and doesn't wait for it.
    """

    type = "start_workflow"
    model_class = CoreStartWorkflowService
    dispatch_types = [DispatchTypes.ACTION]

    allowed_fields = ["workflow_id", "payload"]
    serializer_field_names = ["workflow_id", "payload"]
    simple_formula_fields = ["payload"]

    # The run it starts keeps the payload.
    MAX_PAYLOAD_BYTES = 1024 * 1024

    class SerializedDict(ServiceDict):
        workflow_id: int
        payload: str

    @property
    def serializer_field_overrides(self):
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            "workflow_id": serializers.IntegerField(
                help_text=CoreStartWorkflowService._meta.get_field(
                    "workflow"
                ).help_text,
                required=False,
                allow_null=True,
            ),
            "payload": FormulaSerializerField(
                help_text=CoreStartWorkflowService._meta.get_field("payload").help_text,
                required=False,
            ),
        }

    def check_integration_in_application(
        self, application: Application, values: Dict[str, Any]
    ):
        super().check_integration_in_application(application, values)

        from jadawel.contrib.automation.workflows.models import AutomationWorkflow

        workflow_id = values.get("workflow_id")
        if (
            workflow_id is not None
            and not AutomationWorkflow.objects_and_trash.filter(
                id=workflow_id, automation__workspace_id=application.workspace_id
            ).exists()
        ):
            raise self._workflow_does_not_exist(workflow_id)

    def _workflow_does_not_exist(self, workflow_id: int) -> DRFValidationError:
        # The same when it's in another workspace, or when the user can't use it.
        return DRFValidationError(
            detail=f"The workflow with ID {workflow_id} does not exist.",
            code="invalid_workflow",
        )

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: Optional[CoreStartWorkflowService] = None,
    ) -> Dict[str, Any]:
        from jadawel.contrib.automation.workflows.start import can_start_workflow

        workflow_id = values.get("workflow_id")
        is_new = instance is None or instance.workflow_id != workflow_id
        if (
            workflow_id is not None
            and is_new
            and not can_start_workflow(user, workflow_id)
        ):
            raise self._workflow_does_not_exist(workflow_id)

        return super().prepare_values(values, user, instance)

    def create_instance_from_serialized(
        self, serialized_values, id_mapping, *args, **kwargs
    ):
        from jadawel.contrib.automation.workflows.start import PENDING_TARGETS

        workflow_id = serialized_values.pop("workflow_id", None)
        if getattr(kwargs.get("import_export_config"), "is_publishing", False):
            # The mapping would give the published copy, which is replaced by the next.
            serialized_values["workflow_id"] = workflow_id
            workflow_id = None

        service = super().create_instance_from_serialized(
            serialized_values, id_mapping, *args, **kwargs
        )
        if workflow_id is not None:
            id_mapping.setdefault(PENDING_TARGETS, {})[service.id] = workflow_id
        return service

    def get_schema_name(self, service: CoreStartWorkflowService) -> str:
        return f"StartWorkflow{service.id}Schema"

    def generate_schema(
        self,
        service: CoreStartWorkflowService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        properties = {"run_id": {"type": "number", "title": _("Run ID")}}
        if allowed_fields is not None:
            properties = {k: v for k, v in properties.items() if k in allowed_fields}

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def ensure_payload(self, value: Any) -> Any:
        """Makes sure the payload can be stored with the run it starts."""

        serialized = json.dumps(value, cls=JSONEncoder, ensure_ascii=False)
        if len(serialized.encode()) > self.MAX_PAYLOAD_BYTES:
            raise ValidationError(
                run_message(
                    "payload_too_large",
                    "The data can't be larger than {count} bytes.",
                    count=self.MAX_PAYLOAD_BYTES,
                )
            )
        return json.loads(serialized)

    def formulas_to_resolve(
        self, service: CoreStartWorkflowService
    ) -> list[FormulaToResolve]:
        return [
            FormulaToResolve(
                "payload", service.payload, self.ensure_payload, 'property "payload"'
            )
        ]

    def dispatch_data(
        self,
        service: CoreStartWorkflowService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Dict[str, Any]:
        from jadawel.contrib.automation.workflows.start import start_other_workflow

        workflow, history = start_other_workflow(
            dispatch_context.workflow, service.workflow_id, resolved_values["payload"]
        )
        return {"workflow": workflow, "history": history}

    def dispatch_transform(self, data: Dict[str, Any]) -> DispatchResult:
        history = data["history"]
        return DispatchResult(data={"run_id": history and history.id})

    def check_dispatched_data(self, data: Dict[str, Any]) -> None:
        from jadawel.contrib.automation.workflows.start import check_started

        # Not earlier, because a refusal can disable the other workflow. That, its
        # history and the notification have to stay.
        check_started(data["workflow"], data["history"])


class CoreWaitServiceType(CoreServiceType):
    """
    Waits a number of seconds. The service never sleeps, because that would hold a
    worker: it returns a `PendingDispatch` that says when it has to be resumed.
    """

    type = "wait"
    model_class = CoreWaitService
    dispatch_types = [DispatchTypes.ACTION]

    allowed_fields = ["seconds"]
    serializer_field_names = ["seconds"]
    simple_formula_fields = ["seconds"]

    class SerializedDict(ServiceDict):
        seconds: str

    @property
    def serializer_field_overrides(self):
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            "seconds": FormulaSerializerField(
                help_text=CoreWaitService._meta.get_field("seconds").help_text,
                required=False,
            ),
        }

    def get_schema_name(self, service: CoreWaitService) -> str:
        return f"Wait{service.id}Schema"

    def generate_schema(
        self,
        service: CoreWaitService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        properties = {
            "seconds": {"type": "number", "title": _("Seconds waited")},
            "resumed_at": {
                "type": "string",
                "format": "date-time",
                "title": _("Continued at"),
            },
        }
        if allowed_fields is not None:
            properties = {k: v for k, v in properties.items() if k in allowed_fields}

        return {
            "title": self.get_schema_name(service),
            "type": "object",
            "properties": properties,
        }

    def ensure_seconds(self, value: Any) -> int:
        """
        Only accepts a whole number of seconds up to the maximum. Anything else is
        refused rather than rounded or cut, because the workflow would go on at another
        time than its author meant.
        """

        if isinstance(value, timedelta):
            value = value.total_seconds()

        if value is None or isinstance(value, bool) or not str(value).strip():
            raise ValidationError(
                run_message("seconds_required", "The number of seconds is required.")
            )

        try:
            seconds = Decimal(str(value).strip())
        except InvalidOperation as e:
            raise ValidationError(
                run_message(
                    "seconds_not_a_number", "The value must be a number of seconds."
                )
            ) from e

        # Checked before the conversion to int, which is slow for a huge exponent.
        if not seconds.is_finite() or seconds > settings.AUTOMATION_WAIT_MAX_SECONDS:
            raise ValidationError(
                run_message(
                    "wait_too_long",
                    "The wait can't be longer than {count} seconds.",
                    count=settings.AUTOMATION_WAIT_MAX_SECONDS,
                )
            )
        if seconds < 0 or seconds != seconds.to_integral_value():
            raise ValidationError(
                run_message(
                    "seconds_not_whole",
                    "The value must be a whole number of seconds, zero or more.",
                )
            )

        return int(seconds)

    def formulas_to_resolve(self, service: CoreWaitService) -> list[FormulaToResolve]:
        return [
            FormulaToResolve(
                "seconds", service.seconds, self.ensure_seconds, 'property "seconds"'
            )
        ]

    def dispatch_data(
        self,
        service: CoreWaitService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> DispatchResult:
        seconds = resolved_values["seconds"]

        # A simulation only wants to know what the data looks like.
        if seconds == 0 or dispatch_context.use_sample_data:
            return self.resume_dispatch(service, {"seconds": seconds}, dispatch_context)

        return DispatchResult(
            pending=PendingDispatch(
                resume_at=timezone.now() + timedelta(seconds=seconds),
                state={"seconds": seconds},
            )
        )

    def dispatch_transform(self, data: DispatchResult) -> DispatchResult:
        return data

    def resume_dispatch(
        self,
        service: CoreWaitService,
        state: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> DispatchResult:
        return DispatchResult(
            data={
                "seconds": state["seconds"],
                "resumed_at": timezone.now().isoformat(),
            }
        )


class CoreIteratorServiceType(ListServiceTypeMixin, ServiceType):
    type = "iterator"
    model_class = CoreIteratorService
    dispatch_types = DispatchTypes.ACTION

    allowed_fields = [
        "source",
    ]

    serializer_field_names = [
        "source",
    ]

    class SerializedDict(ServiceDict):
        source: str

    simple_formula_fields = [
        "source",
    ]

    @property
    def serializer_field_overrides(self):
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            "source": FormulaSerializerField(
                help_text=CoreIteratorService._meta.get_field("source").help_text,
                required=False,
            ),
        }

    def get_schema_name(self, service: CoreSMTPEmailService) -> str:
        return f"Iterator{service.id}Schema"

    def generate_schema(
        self,
        service: CoreIteratorService,
        allowed_fields: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        if service.sample_data and (
            allowed_fields is None or "items" in allowed_fields
        ):
            schema_builder = SchemaBuilder()
            schema_builder.add_object(service.sample_data["data"]["results"])
            schema = schema_builder.to_schema()

            # Sometimes there is no items if the array is empty
            if "items" in schema:
                return {
                    **schema,
                    "title": self.get_schema_name(service),
                }
            else:
                return None
        else:
            return None

    def formulas_to_resolve(self, service: CoreRouterService) -> list[FormulaToResolve]:
        """
        Returns the formula to resolve for this service.
        """

        return [
            FormulaToResolve(
                "source",
                service.source,
                ensure_array,
                "'source' property",
            )
        ]

    def dispatch_data(
        self,
        service: CoreSMTPEmailService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Any:
        return {"results": resolved_values["source"], "has_next_page": False}

    def dispatch_transform(
        self,
        data: Any,
    ) -> DispatchResult:
        return DispatchResult(data=data)
