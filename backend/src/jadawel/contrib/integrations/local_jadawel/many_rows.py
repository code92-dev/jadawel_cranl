"""The services that add or update many rows of a table at once."""

from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Q

from rest_framework.exceptions import ValidationError as DRFValidationError

from arabase.run_messages import (
    RunMessage,
    known_message,
    message_of,
    run_message,
)
from jadawel.contrib.database.api.fields.serializers import FileFieldRequestSerializer
from jadawel.contrib.database.api.rows.serializers import (
    RowSerializer,
    get_row_serializer_class,
)
from jadawel.contrib.database.api.utils import extract_field_ids_from_list
from jadawel.contrib.database.api.views.utils import get_additional_hidden_field_ids
from jadawel.contrib.database.fields.constants import RESERVED_JADAWEL_FIELD_NAMES
from jadawel.contrib.database.fields.exceptions import FieldDataConstraintException
from jadawel.contrib.database.fields.field_types import (
    LinkRowFieldType,
    SelectOptionBaseFieldType,
)
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.fields.operations import WriteFieldValuesOperationType
from jadawel.contrib.database.fields.registries import FieldType
from jadawel.contrib.database.rows.actions import (
    CreateRowsActionType,
    UpdateRowsActionType,
)
from jadawel.contrib.database.rows.exceptions import (
    CannotCreateRowsInTable,
    RowDoesNotExist,
)
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.rows.operations import UpdateDatabaseRowOperationType
from jadawel.contrib.database.table.models import GeneratedTableModel, Table
from jadawel.contrib.database.table.operations import (
    CreateRowDatabaseTableOperationType,
)
from jadawel.contrib.integrations.local_jadawel.models import (
    LocalJadawelCreateRows,
    LocalJadawelManyRowsService,
    LocalJadawelUpdateRows,
)
from jadawel.contrib.integrations.local_jadawel.service_types import (
    LocalJadawelTableServiceType,
)
from jadawel.contrib.integrations.local_jadawel.utils import (
    guess_cast_function_from_response_serializer_field,
)
from jadawel.core.exceptions import PermissionException
from jadawel.core.formula.validator import ensure_array, ensure_deserialized_json
from jadawel.core.handler import CoreHandler
from jadawel.core.services.dispatch_context import DispatchContext
from jadawel.core.services.exceptions import (
    ServiceImproperlyConfiguredDispatchException,
    UnexpectedDispatchException,
)
from jadawel.core.services.registries import DispatchTypes
from jadawel.core.services.types import DispatchResult, FormulaToResolve
from jadawel.core.types import PermissionCheck
from jadawel.core.user_files.handler import UserFileHandler

MAX_REPORTED_ERRORS = 5


def _get_error_text(error: Exception) -> str:
    """The first message of a Django or REST framework validation error."""

    detail = getattr(error, "detail", None)
    if detail is None:
        return message_of(error)

    while isinstance(detail, (list, dict)):
        values = list(detail.values()) if isinstance(detail, dict) else detail
        # The items without an error are empty.
        detail = next((value for value in values if value), "")
    return known_message(str(detail))


def _get_value_error(field: Field, error: Union[str, Exception]) -> RunMessage:
    return run_message(
        "field_value_error",
        'Value error for field "{field}": {error}',
        field=field.name,
        error=_get_error_text(error) if isinstance(error, Exception) else error,
    )


class LocalJadawelManyRowsServiceType(LocalJadawelTableServiceType):
    """
    What adding and updating many rows have in common. The rows come from one formula: a
    list, or a text with a JSON list, of objects with the name of a field as key.

    All rows are saved, or none of them: every problem is looked for first, and they
    are saved in one transaction.
    """

    dispatch_types = [DispatchTypes.ACTION]
    returns_list = True

    # What the authorized user must be allowed to do with the table.
    operation_type = None

    allowed_fields = LocalJadawelTableServiceType.allowed_fields + ["rows"]
    serializer_field_names = LocalJadawelTableServiceType.serializer_field_names + [
        "rows"
    ]
    simple_formula_fields = LocalJadawelTableServiceType.simple_formula_fields + [
        "rows"
    ]

    class SerializedDict(LocalJadawelTableServiceType.SerializedDict):
        rows: str

    @property
    def serializer_field_overrides(self):
        from jadawel.core.formula.serializers import FormulaSerializerField

        return {
            **super().serializer_field_overrides,
            "rows": FormulaSerializerField(
                help_text=self.model_class._meta.get_field("rows").help_text,
                required=False,
            ),
        }

    def _save(
        self,
        user: AbstractUser,
        table: Table,
        model: GeneratedTableModel,
        rows_values: List[Dict[str, Any]],
    ) -> List[GeneratedTableModel]:
        """Saves the values, and returns the rows in the same order."""

        raise NotImplementedError

    def _prepare_row_ids(
        self, rows: List[Dict[str, Any]], errors: Dict[int, str]
    ) -> List[Dict[str, Any]]:
        """
        Returns the values every row starts with. Rows with a problem are added to
        `errors`.
        """

        return [{} for _ in rows]

    def ensure_rows(self, value: Any) -> List[Any]:
        """
        Returns the list of rows in the value of the formula. The number of rows is
        checked before anything else is done with them.
        """

        rows = ensure_deserialized_json(value)
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            raise UnexpectedDispatchException(
                run_message(
                    "rows_not_a_list",
                    "The rows have to be a list, or a text with a list in JSON.",
                )
            )

        maximum = settings.AUTOMATION_MAX_ROWS_PER_STEP
        if len(rows) > maximum:
            raise UnexpectedDispatchException(
                run_message(
                    "too_many_rows",
                    "There are {count} rows, but this step can save {max} at once at "
                    "most. Nothing was saved.",
                    count=len(rows),
                    max=maximum,
                )
            )
        return rows

    def formulas_to_resolve(
        self, service: LocalJadawelManyRowsService
    ) -> List[FormulaToResolve]:
        return [
            FormulaToResolve("rows", service.rows, self.ensure_rows, 'property "rows"')
        ]

    def _check_table_permission(self, user: Optional[AbstractUser], table: Table):
        try:
            if user is None:
                raise PermissionException()
            CoreHandler().check_permissions(
                user,
                self.operation_type,
                workspace=table.database.workspace,
                context=table,
            )
        except PermissionException as exc:
            raise ServiceImproperlyConfiguredDispatchException(
                run_message(
                    "table_forbidden",
                    "The user of the integration isn't allowed to do this in the table. "
                    "Nothing was saved.",
                )
            ) from exc

    def _raise_errors(self, errors: Dict[int, str]):
        if not errors:
            return

        messages = [
            run_message(
                "row_error", "Row {row}: {error}", row=index + 1, error=errors[index]
            )
            for index in sorted(errors)[:MAX_REPORTED_ERRORS]
        ]
        if len(errors) > MAX_REPORTED_ERRORS:
            messages.append(
                run_message(
                    "more_rows_failed",
                    "{count} more rows failed.",
                    count=len(errors) - MAX_REPORTED_ERRORS,
                )
            )
        raise UnexpectedDispatchException(
            run_message("rows_failed", "{errors} Nothing was saved.", errors=messages)
        )

    def _get_field_objects(
        self, user: AbstractUser, table: Table, model: GeneratedTableModel
    ) -> Tuple[Dict[str, Dict], set]:
        """
        Returns the fields by every key a row can have for them, and the ids of those the
        user may not change. The fields that are hidden from the user are left out, as if
        they didn't exist.
        """

        hidden_field_ids = get_additional_hidden_field_ids(user, table)
        field_objects = [
            field_object
            for field_object in model.get_field_objects()
            if field_object["field"].id not in hidden_field_ids
        ]

        by_key = {}
        for field_object in field_objects:
            field = field_object["field"]
            by_key[str(field.id)] = by_key[field.db_column] = field_object
        # Last, because a name comes first when it looks like the id of another field.
        for field_object in field_objects:
            by_key[field_object["field"].name] = field_object

        checks = CoreHandler().check_multiple_permissions(
            [
                PermissionCheck(user, WriteFieldValuesOperationType.type, fo["field"])
                for fo in field_objects
            ],
            workspace=table.database.workspace,
        )
        forbidden_field_ids = {
            check.context.id for check, allowed in checks.items() if not allowed
        }
        return by_key, forbidden_field_ids

    def _get_cast_function(
        self, field: Field, field_type: FieldType, serializer_field, service
    ) -> Optional[Callable]:
        """
        Returns the function that turns a value into what the field accepts. A file, an
        option and a linked row can also be given the way a step that reads rows returns
        them.
        """

        cast = guess_cast_function_from_response_serializer_field(
            serializer_field, service
        )

        if isinstance(field_type, (SelectOptionBaseFieldType, LinkRowFieldType)):
            # An option of another field only has its name in common with this field.
            option_ids = (
                {option.id for option in field.select_options.all()}
                if isinstance(field_type, SelectOptionBaseFieldType)
                else None
            )

            def simplify(value):
                if isinstance(value, list):
                    return [simplify(item) for item in value]
                if not isinstance(value, dict) or "id" not in value:
                    return value
                if option_ids is None or value["id"] in option_ids:
                    return value["id"]
                return value.get("value")

            return lambda value: cast(simplify(value)) if cast else simplify(value)

        if not isinstance(serializer_field, FileFieldRequestSerializer):
            return cast

        def cast_files(value):
            for file in ensure_array(value):
                if isinstance(file, dict) and file.get("__file__") and "url" in file:
                    name = urlparse(str(file["url"])).path.rstrip("/").split("/")[-1]
                    if not UserFileHandler().is_user_file_name(name):
                        # Hundreds of downloads would hold the worker for too long.
                        raise ValidationError(
                            run_message(
                                "file_from_web",
                                "Files can't be fetched from a web address in this "
                                "step.",
                            )
                        )
            return cast(value)

        return cast_files

    def _find_linked_rows(
        self,
        model: GeneratedTableModel,
        rows_values: List[Dict[str, Any]],
        errors: Dict[int, str],
    ):
        """
        Replaces the names of linked rows by their ids. A row with a name or an id that
        doesn't exist is added to `errors`. There is one query for every linked table.
        """

        field_objects_by_table = defaultdict(list)
        for field_object in model.get_field_objects():
            if isinstance(field_object["type"], LinkRowFieldType) and any(
                values.get(field_object["name"]) for values in rows_values
            ):
                field_objects_by_table[field_object["field"].link_row_table_id].append(
                    field_object
                )

        for field_objects in field_objects_by_table.values():
            linked_values = {
                value.strip() if isinstance(value, str) else value
                for values in rows_values
                for field_object in field_objects
                for value in values.get(field_object["name"]) or []
            }
            id_by_value, error_by_value = self._get_linked_row_ids(
                field_objects[0], linked_values
            )
            for index, values in enumerate(rows_values):
                for field_object in field_objects:
                    field, name = field_object["field"], field_object["name"]
                    if index in errors or not values.get(name):
                        continue
                    row_ids = []
                    for value in values[name]:
                        value = value.strip() if isinstance(value, str) else value
                        if value not in id_by_value:
                            errors[index] = _get_value_error(
                                field, error_by_value[value]
                            )
                            break
                        row_ids.append(id_by_value[value])
                    values[name] = row_ids

    def _get_linked_row_ids(
        self, field_object: Dict[str, Any], linked_values: Set[Union[int, str]]
    ) -> Tuple[Dict[Union[int, str], int], Dict[Union[int, str], str]]:
        """
        Looks up rows of the table this field links to.

        :param linked_values: Their ids and names.
        :return: The id of the row for every value that has one, and what is wrong with
            each of the others.
        """

        related_model, primary = field_object[
            "type"
        ]._get_related_model_and_primary_field(field_object["field"])
        _, max_id = connection.ops.integer_field_range(
            related_model._meta.pk.get_internal_type()
        )
        error_by_value, row_ids, names = {}, [], []
        for value in linked_values:
            if isinstance(value, int):
                error_by_value[value] = run_message(
                    "linked_row_id_not_found",
                    "The linked table has no row with the id {id}.",
                    id=value,
                )
                if 0 < value <= max_id:
                    row_ids.append(value)
            elif not primary["type"].can_get_unique_values:
                error_by_value[value] = run_message(
                    "linked_row_name_unsupported",
                    "The rows of the linked table can't be found by their name, because "
                    "of the type of its primary field. Use the id instead.",
                )
            else:
                error_by_value[value] = run_message(
                    "linked_row_name_not_found",
                    'The linked table has no row "{name}".',
                    name=value,
                )
                try:
                    names.append(
                        primary["type"].parse_field_value_for_db(
                            primary["field"], value
                        )
                    )
                except ValidationError:
                    # No row can have this name, for example a text for a number.
                    pass

        id_by_value = {}
        if row_ids or names:
            # The first row of those with the same name comes last, and counts.
            for row in reversed(
                related_model.objects.filter(
                    Q(id__in=row_ids) | Q(**{f"{primary['name']}__in": names})
                )
            ):
                id_by_value[row.id] = row.id
                if names:
                    name = primary["type"].get_export_value(
                        getattr(row, primary["name"]), primary
                    )
                    id_by_value[str(name)] = row.id
        return id_by_value, error_by_value

    def _prepare_rows(
        self,
        service: LocalJadawelManyRowsService,
        user: AbstractUser,
        model: GeneratedTableModel,
        rows: List[Any],
    ) -> List[Dict[str, Any]]:
        """
        Turns the rows into values that can be saved, or raises an error that tells what
        is wrong with which rows.
        """

        errors = {
            index: run_message(
                "row_not_an_object",
                "It has to be an object with the names of fields as keys.",
            )
            for index, row in enumerate(rows)
            if not isinstance(row, dict)
        }
        self._raise_errors(errors)

        rows_values = self._prepare_row_ids(rows, errors)
        by_key, forbidden_field_ids = self._get_field_objects(
            user, service.table, model
        )
        # Made once for every field instead of for every value.
        serializer_fields = {}

        for index, row in enumerate(rows):
            for key, value in row.items():
                if index in errors:
                    break
                if key in RESERVED_JADAWEL_FIELD_NAMES:
                    continue
                if key not in by_key:
                    errors[index] = run_message(
                        "field_not_found",
                        'The table has no field "{field}".',
                        field=key,
                    )
                    continue

                field_object = by_key[key]
                field, field_type = field_object["field"], field_object["type"]
                if field_type.read_only or field.read_only:
                    # So that rows that were read from a table can be used as they are.
                    continue
                if field.id in forbidden_field_ids:
                    errors[index] = run_message(
                        "field_forbidden",
                        'The user of the integration can\'t change field "{field}".',
                        field=field.name,
                    )
                    continue

                if field.id not in serializer_fields:
                    serializer_field = field_type.get_serializer_field(field)
                    serializer_fields[field.id] = (
                        serializer_field,
                        self._get_cast_function(
                            field, field_type, serializer_field, service
                        ),
                    )
                serializer_field, cast = serializer_fields[field.id]
                try:
                    if cast and not (value is None and serializer_field.allow_null):
                        value = cast(value)
                    rows_values[index][field.db_column] = (
                        serializer_field.run_validation(value)
                    )
                except (
                    ValidationError,
                    DRFValidationError,
                    ServiceImproperlyConfiguredDispatchException,
                ) as exc:
                    errors[index] = _get_value_error(field, exc)
        self._raise_errors(errors)

        self._find_linked_rows(model, rows_values, errors)
        self._raise_errors(errors)

        _, failing_rows = RowHandler().prepare_rows_in_bulk(
            model._field_objects, rows_values, generate_error_report=True
        )
        for index, row_errors in failing_rows.items():
            db_column, (error, *_) = next(iter(row_errors.items()))
            errors[index] = _get_value_error(by_key[db_column]["field"], error)
        self._raise_errors(errors)

        return rows_values

    def dispatch_data(
        self,
        service: LocalJadawelManyRowsService,
        resolved_values: Dict[str, Any],
        dispatch_context: DispatchContext,
    ) -> Dict[str, Any]:
        """
        Saves the rows with the rights of the authorized user of the integration.

        :param service: The service that says in which table to save them.
        :param resolved_values: Has the list of rows as `rows`.
        :param dispatch_context: The context used for the dispatch.
        :return: The saved rows.
        """

        if service.integration is None or service.integration.trashed:
            raise ServiceImproperlyConfiguredDispatchException(
                run_message(
                    "integration_trashed",
                    "The integration used by this service is in the trash.",
                )
            )

        table = service.table
        service.integration = service.integration.specific
        user = service.integration.authorized_user
        self._check_table_permission(user, table)

        model = table.get_model()
        rows = []
        if resolved_values["rows"]:
            rows_values = self._prepare_rows(
                service, user, model, resolved_values["rows"]
            )
            try:
                with transaction.atomic():
                    rows = self._save(user, table, model, rows_values)
            except PermissionException as exc:
                raise ServiceImproperlyConfiguredDispatchException(
                    run_message(
                        "values_forbidden",
                        "The user of the integration isn't allowed to save these "
                        "values. Nothing was saved.",
                    )
                ) from exc
            except FieldDataConstraintException as exc:
                raise UnexpectedDispatchException(
                    run_message(
                        "table_rule_broken",
                        "A row breaks a rule of the table, such as a field that can't "
                        "have the same value twice. Nothing was saved.",
                    )
                ) from exc

        hidden_field_ids = self._get_hidden_field_ids(service)
        field_ids = {fo["field"].id for fo in model.get_field_objects()}
        used_field_names = self.get_used_field_names(service, dispatch_context)
        if used_field_names is not None:
            field_ids &= set(extract_field_ids_from_list(used_field_names))

        return {
            "results": rows,
            "jadawel_table_model": model,
            "field_ids": field_ids - hidden_field_ids,
        }

    def dispatch_transform(self, dispatch_data: Dict[str, Any]) -> DispatchResult:
        model = dispatch_data["jadawel_table_model"]
        serializer = get_row_serializer_class(
            model,
            RowSerializer,
            is_response=True,
            field_ids=dispatch_data["field_ids"],
            user_field_names=True,
        )
        return DispatchResult(
            data=self._prepare_result(
                model,
                {
                    "results": serializer(dispatch_data["results"], many=True).data,
                    "has_next_page": False,
                },
            )
        )

    def import_path(self, path, id_mapping):
        """Updates the field id in a path like `[0, "field_1"]`."""

        if len(path) < 2 or not str(path[1]).startswith("field_"):
            return path

        row, db_column, *rest = path
        return [
            row,
            self.import_property_name(db_column, id_mapping) or db_column,
            *rest,
        ]

    def import_context_path(
        self, path: List[str], id_mapping: Dict[int, int], **kwargs
    ):
        return self.import_path(path, id_mapping)


class LocalJadawelCreateRowsServiceType(LocalJadawelManyRowsServiceType):
    type = "local_jadawel_create_rows"
    model_class = LocalJadawelCreateRows
    operation_type = CreateRowDatabaseTableOperationType.type

    def _save(self, user, table, model, rows_values):
        try:
            return CreateRowsActionType.do(
                user=user, table=table, rows_values=rows_values, model=model
            )
        except CannotCreateRowsInTable as exc:
            raise ServiceImproperlyConfiguredDispatchException(
                run_message(
                    "table_has_data_sync",
                    "Rows can't be added to table {table} because it has a data sync.",
                    table=table.id,
                )
            ) from exc


class LocalJadawelUpdateRowsServiceType(LocalJadawelManyRowsServiceType):
    type = "local_jadawel_update_rows"
    model_class = LocalJadawelUpdateRows
    operation_type = UpdateDatabaseRowOperationType.type

    def _prepare_row_ids(self, rows, errors):
        rows_values = []
        first_index_by_id = {}
        for index, row in enumerate(rows):
            row_id = row.get("id")
            if isinstance(row_id, float) and row_id.is_integer():
                row_id = int(row_id)
            if (
                isinstance(row_id, bool)
                or not str(row_id).strip().isdecimal()
                or not 0 < int(row_id) < 2**63
            ):
                errors[index] = run_message(
                    "row_id_missing", 'It needs the id of the row to update as "id".'
                )
            else:
                row_id = int(row_id)
                if row_id in first_index_by_id:
                    errors[index] = run_message(
                        "row_id_repeated",
                        "Row {row} already has the id {id}.",
                        row=first_index_by_id[row_id] + 1,
                        id=row_id,
                    )
                first_index_by_id.setdefault(row_id, index)
            rows_values.append({"id": row_id})
        return rows_values

    def _save(self, user, table, model, rows_values):
        try:
            rows = UpdateRowsActionType.do(
                user, table, rows_values, model=model
            ).updated_rows
        except RowDoesNotExist as exc:
            index_by_id = {row["id"]: index for index, row in enumerate(rows_values)}
            self._raise_errors(
                {
                    index_by_id[row_id]: run_message(
                        "row_not_found",
                        "The row with id {id} does not exist.",
                        id=row_id,
                    )
                    for row_id in exc.ids
                }
            )
            raise

        rows_by_id = {row.id: row for row in rows}
        return [rows_by_id[row["id"]] for row in rows_values]
