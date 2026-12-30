"""Reading and saving rows for an interactive page.

Everything goes through the normal row actions, so permissions, undo, history,
webhooks and live updates behave as they do for a save in the grid. What this
module adds is the page's own narrower set of fields: a field outside it does not
exist here, in values, filters, sorts, search and errors alike.
"""

import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any, Callable, Optional

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from arabase.views.app.access import AppTable, PageAppAccess, is_field_read_only
from arabase.views.app.constants import (
    ADD,
    DEFAULT_PAGE_SIZE,
    EDIT,
    MAX_FILTER_VALUE_LENGTH,
    MAX_FILTERS,
    MAX_PAGE_SIZE,
    MAX_SEARCH_LENGTH,
    MAX_SORTS,
    READ,
    WRITE_MEMORY_HOURS,
)
from arabase.views.app.exceptions import PageAppError
from arabase.views.models import PageAppWrite
from jadawel.api.exceptions import RequestBodyValidationException
from jadawel.api.utils import validate_data
from jadawel.contrib.database.api.rows.serializers import (
    RowSerializer,
    get_row_serializer_class,
)
from jadawel.contrib.database.fields.exceptions import (
    FieldDataConstraintException,
    OrderByFieldNotPossible,
    SelectOptionDoesNotBelongToField,
)
from jadawel.contrib.database.fields.registries import field_type_registry
from jadawel.contrib.database.rows.actions import (
    CreateRowActionType,
    UpdateRowsActionType,
)
from jadawel.contrib.database.rows.exceptions import (
    CannotCreateRowsInTable,
    RowDoesNotExist,
)
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.search.handler import SearchHandler
from jadawel.contrib.database.views.registries import view_filter_type_registry
from jadawel.core.exceptions import PermissionException
from jadawel.core.user_files.exceptions import UserFileDoesNotExist

REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
FIELD_KEY = re.compile(r"^field_([1-9]\d{0,17})$")

# A file's address opens it for anybody who has it, so a page only gets the name
# people see. These also occur inside lookups of a file field.
FILE_SECRETS = {"url", "name", "thumbnails"}

# The filter types an operator may turn into; the first that fits the field wins.
FILTERS = {
    "equal": (
        "boolean",
        "single_select_equal",
        "multiple_select_has",
        "multiple_collaborators_has",
        "link_row_has",
        "date_is",
        "equal",
    ),
    "not_equal": (
        "single_select_not_equal",
        "multiple_select_has_not",
        "multiple_collaborators_has_not",
        "link_row_has_not",
        "date_is_not",
        "not_equal",
    ),
    "contains": ("contains",),
    "higher_than": ("date_is_after", "higher_than"),
    "lower_than": ("date_is_before", "lower_than"),
    "empty": ("empty",),
    "not_empty": ("not_empty",),
    "link_row_has": ("link_row_has",),
}
OPTION_FILTERS = {
    "single_select_equal",
    "single_select_not_equal",
    "multiple_select_has",
    "multiple_select_has_not",
}
ID_FILTERS = {
    "link_row_has",
    "link_row_has_not",
    "multiple_collaborators_has",
    "multiple_collaborators_has_not",
}
PARSED_FILTERS = {"equal", "not_equal", "higher_than", "lower_than"}


def _digest(value: Any) -> str:
    content = json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _is_storable(value: Any) -> bool:
    """Whether every text in a value is one the database can hold. It has no NUL
    character and no half of a surrogate pair, and answers either with an error."""

    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return "\x00" not in value
    if isinstance(value, list):
        return all(_is_storable(item) for item in value)
    if isinstance(value, dict):
        return all(_is_storable(item) for pair in value.items() for item in pair)
    return True


def _echo_name(name: Any) -> str:
    """A name the page sent, safe to send back."""

    return str(name)[:255].encode("utf-8", "replace").decode("utf-8")


def _without_file_addresses(value: Any) -> Any:
    if isinstance(value, list):
        return [_without_file_addresses(item) for item in value]
    if isinstance(value, dict):
        is_file = "mime_type" in value or "thumbnails" in value
        return {
            key: _without_file_addresses(item)
            for key, item in value.items()
            if not (is_file and key in FILE_SECRETS)
        }
    return value


def _identity(value: Any) -> Any:
    """What a cell holds, without the texts of the options and rows it points to:
    renaming a customer must not make every open invoice form a conflict."""

    if isinstance(value, dict):
        return value.get("id", value)
    if isinstance(value, (list, tuple)):
        items = [_identity(item) for item in value]
        return sorted(items, key=str)
    return value


class PageAppRows:
    """One call of one person on one page."""

    def __init__(self, access: PageAppAccess, document: Optional[str]):
        self.access = access
        self.document = document
        self.user = access.user

    # -- reading ------------------------------------------------------------

    def list(self, key: str, query: dict) -> dict:
        table = self.access.require(key, READ, self.document)
        page = self._whole_number(query.get("page"), 1, 1, 10**6)
        size = self._whole_number(
            query.get("size"), DEFAULT_PAGE_SIZE, 1, MAX_PAGE_SIZE
        )
        model = table.table.get_model()
        queryset = model.objects.all().enhance_by_fields()
        queryset = self._search(table, queryset, query.get("search"))
        queryset = self._filter(table, queryset, query.get("filters"))
        queryset = self._sort(table, queryset, query.get("sort"))
        start = (page - 1) * size
        return {
            "rows": self._describe_rows(table, model, queryset[start : start + size]),
            "count": queryset.count(),
            "page": page,
            "size": size,
        }

    def get(self, key: str, row_id: int) -> dict:
        table = self.access.require(key, READ, self.document)
        return self._get(table, row_id)

    def _get(self, table: AppTable, row_id: int) -> dict:
        model = table.table.get_model()
        try:
            row = RowHandler().get_row(
                self.user,
                table.table,
                row_id,
                model=model,
                base_queryset=model.objects.all().enhance_by_fields(),
            )
        except RowDoesNotExist as exc:
            raise PageAppError("failed", reason="row_not_found") from exc
        return self._describe_rows(table, model, [row])[0]

    def _describe_rows(self, table: AppTable, model, rows) -> list[dict]:
        rows = list(rows)
        serializer_class = get_row_serializer_class(
            model, RowSerializer, is_response=True, field_ids=set(table.fields)
        )
        keys = {f"field_{field_id}": field for field_id, field in table.fields.items()}
        described = []
        for data in serializer_class(rows, many=True).data:
            raw = {name: data.get(name) for name in keys}
            version = {
                name: _identity(raw[name])
                for name, field in keys.items()
                # A calculated value may change without anybody changing the row.
                if not field_type_registry.get_by_model(field).read_only
            }
            described.append(
                {
                    "id": data["id"],
                    "order": data["order"],
                    "version": _digest(version)[:32],
                    "raw": _without_file_addresses(raw),
                }
            )
        return described

    @staticmethod
    def _whole_number(value: Any, default: int, low: int, high: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int) or value < low:
            raise PageAppError("invalid")
        return min(value, high)

    def _search(self, table: AppTable, queryset, search: Any):
        if search is None or search == "":
            return queryset
        if (
            not isinstance(search, str)
            or len(search) > MAX_SEARCH_LENGTH
            or not _is_storable(search)
        ):
            raise PageAppError("invalid")
        if not search.strip():
            return queryset
        return queryset.search_all_fields(
            search,
            only_search_by_field_ids=set(table.fields),
            search_mode=SearchHandler.get_default_search_mode_for_table(table.table),
        )

    def _find_field(self, table: AppTable, name: Any):
        """A field by ``field_<id>`` or name, among those this page may use."""

        if not isinstance(name, str):
            return None
        match = FIELD_KEY.match(name)
        if match and int(match.group(1)) in table.fields:
            return table.fields[int(match.group(1))]
        for field in table.fields.values():
            if field.name == name:
                return field
        return None

    def _filter(self, table: AppTable, queryset, filters: Any):
        if not filters:
            return queryset
        if (
            not isinstance(filters, list)
            or len(filters) > MAX_FILTERS
            or not all(isinstance(item, dict) for item in filters)
        ):
            raise PageAppError("invalid")
        built: dict[str, list[str]] = {}
        for item in filters:
            name = item.get("field")
            field = self._find_field(table, name)
            if field is None:
                raise PageAppError("invalid", fields={_echo_name(name): ["unknown"]})
            made = self._make_filter(field, item.get("op"), item.get("value"))
            if made is None:
                raise PageAppError("invalid", fields={field.name: ["invalid_filter"]})
            filter_type, value = made
            built.setdefault(f"filter__field_{field.id}__{filter_type}", []).append(
                value
            )
        return queryset.filter_by_fields_object(
            built, "AND", only_filter_by_field_ids=set(table.fields)
        )

    def _make_filter(
        self, field, operator: Any, value: Any
    ) -> Optional[tuple[str, str]]:
        """A view filter and its value, or None when it cannot work.

        The view filters read an unusable value as "no filter", which would show
        every row and look like an answer, so such a value is refused here.
        """

        if not isinstance(operator, str) or operator not in FILTERS:
            return None
        filter_type = None
        for name in FILTERS[operator]:
            candidate = view_filter_type_registry.get(name)
            if candidate.field_is_compatible(field):
                filter_type = name
                break
        if filter_type is None:
            return None
        if filter_type in ("empty", "not_empty"):
            return filter_type, ""
        if filter_type == "boolean":
            text = str(value).lower()
            return (filter_type, text) if text in ("true", "false") else None
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            return None
        text = str(value).strip()
        if not text or len(text) > MAX_FILTER_VALUE_LENGTH or not _is_storable(text):
            return None
        if filter_type in OPTION_FILTERS:
            option_id = self._option_id(field, value)
            return None if option_id is None else (filter_type, str(option_id))
        if filter_type in ID_FILTERS:
            return (filter_type, text) if re.match(r"^[1-9]\d{0,17}$", text) else None
        if filter_type.startswith("date_"):
            return self._date_filter(field, filter_type, text)
        if filter_type in PARSED_FILTERS:
            field_type = field_type_registry.get_by_model(field)
            model_field = field.table.get_model()._meta.get_field(field.db_column)
            try:
                if field_type.parse_filter_value(field, model_field, text) is None:
                    return None
            except Exception:
                return None
        return filter_type, text

    def _date_filter(
        self, field, filter_type: str, text: str
    ) -> Optional[tuple[str, str]]:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", text):
            return None
        try:
            date.fromisoformat(text)
        except ValueError:
            return None
        time_zone = getattr(field, "date_force_timezone", None)
        time_zone = time_zone or self.user.profile.timezone or "UTC"
        return filter_type, f"{time_zone}?{text}?exact_date"

    @staticmethod
    def _option_id(field, value: Any) -> Optional[int]:
        """An option by id or by its text."""

        options = getattr(field, "select_options", None)
        if options is None:
            # A formula's options belong to another field: only an id can match.
            return value if isinstance(value, int) else None
        options = list(options.all())
        for option in options:
            if isinstance(value, str) and option.value == value.strip():
                return option.id
        for option in options:
            if str(option.id) == str(value).strip():
                return option.id
        return None

    def _sort(self, table: AppTable, queryset, sort: Any):
        if not sort:
            return queryset
        if (
            not isinstance(sort, list)
            or len(sort) > MAX_SORTS
            or not all(isinstance(item, dict) for item in sort)
        ):
            raise PageAppError("invalid")
        parts = []
        for item in sort:
            name = item.get("field")
            field = self._find_field(table, name)
            if field is None:
                raise PageAppError("invalid", fields={_echo_name(name): ["unknown"]})
            if item.get("dir", "asc") not in ("asc", "desc"):
                raise PageAppError("invalid", fields={field.name: ["invalid_sort"]})
            sign = "-" if item.get("dir") == "desc" else ""
            try:
                queryset.order_by_fields_string(
                    f"{sign}field_{field.id}", False, set(table.fields)
                )
            except OrderByFieldNotPossible as exc:
                raise PageAppError(
                    "invalid", fields={field.name: ["invalid_sort"]}
                ) from exc
            parts.append(f"{sign}field_{field.id}")
        return queryset.order_by_fields_string(
            ",".join(parts), False, set(table.fields)
        )

    # -- saving -------------------------------------------------------------

    def create(self, key: str, values: Any, request_id: Any) -> dict:
        table = self.access.require(key, ADD, self.document)
        prepared = self._prepare_values(table, values)

        def save() -> int:
            row = CreateRowActionType.do(
                self.user, table.table, prepared, model=table.table.get_model()
            )
            return row.id

        row_id = self._once(request_id, [key, table.table.id, "create", values], save)
        if not table.can[READ]:
            # May add but not read. The row itself is not looked at: it already holds
            # what the page may not have, such as a linked row's name, and for a
            # repeated request what others wrote since.
            raw = {
                self._find_field(table, name).db_column: value
                for name, value in values.items()
            }
            return {"id": row_id, "raw": raw}
        return self._saved(table, row_id)

    def update(
        self, key: str, row_id: int, values: Any, version: Any, request_id: Any
    ) -> dict:
        table = self.access.require(key, EDIT, self.document)
        prepared = self._prepare_values(table, values)
        if not isinstance(version, str) or not version:
            raise PageAppError("invalid")

        def save() -> int:
            model = table.table.get_model()
            # Locked first and read after, so what is compared is what is changed.
            try:
                RowHandler().get_row_for_update(
                    self.user, table.table, row_id, model=model
                )
            except RowDoesNotExist as exc:
                raise PageAppError("failed", reason="row_not_found") from exc
            current = self._get(table, row_id)
            if current["version"] != version:
                raise PageAppError("conflict", current=current)
            UpdateRowsActionType.do(
                self.user, table.table, [{"id": row_id, **prepared}], model=model
            )
            return row_id

        content = [key, table.table.id, "update", row_id, values, version]
        self._once(request_id, content, save)
        return self._saved(table, row_id)

    def _saved(self, table: AppTable, row_id: int) -> dict:
        model = table.table.get_model()
        rows = model.objects.filter(id=row_id).enhance_by_fields()
        described = self._describe_rows(table, model, rows)
        if not described:
            # Repeated after the row was deleted.
            raise PageAppError("failed", reason="row_not_found")
        return described[0]

    def _once(self, request_id: Any, content: list, save: Callable[[], int]) -> int:
        """Run a save, or give the row of the same save that was already made.

        A second request with the id waits for the first on the unique index, so
        two at the same moment also make one row.
        """

        if not isinstance(request_id, str) or not REQUEST_ID.match(request_id):
            raise PageAppError("invalid")
        view_id = self.access.view.id
        digest = _digest(content)
        PageAppWrite.objects.filter(
            user=self.user,
            view_id=view_id,
            created_on__lt=timezone.now() - timedelta(hours=WRITE_MEMORY_HOURS),
        ).delete()
        try:
            with transaction.atomic():
                write = PageAppWrite.objects.create(
                    user=self.user,
                    view_id=view_id,
                    request_id=request_id,
                    digest=digest,
                )
        except IntegrityError:
            earlier = PageAppWrite.objects.get(
                user=self.user, view_id=view_id, request_id=request_id
            )
            if earlier.digest != digest:
                raise PageAppError("invalid", reason="request_reused") from None
            return earlier.row_id
        try:
            write.row_id = save()
        except PermissionException as exc:
            raise PageAppError("not_allowed") from exc
        except CannotCreateRowsInTable as exc:
            raise PageAppError("not_allowed") from exc
        except RowDoesNotExist as exc:
            raise PageAppError("invalid") from exc
        except (
            FieldDataConstraintException,
            SelectOptionDoesNotBelongToField,
            UserFileDoesNotExist,
            ValidationError,
        ) as exc:
            # Their texts may name a value or field outside this page.
            raise PageAppError("invalid") from exc
        write.save(update_fields=["row_id"])
        return write.row_id

    def _prepare_values(self, table: AppTable, values: Any) -> dict:
        if not isinstance(values, dict):
            raise PageAppError("invalid")
        errors: dict[str, list[str]] = {}
        given: dict[str, Any] = {}
        for name, value in values.items():
            field = self._find_field(table, name)
            if field is None:
                errors[_echo_name(name)] = ["unknown"]
            elif field.id not in table.writable or is_field_read_only(field):
                errors[field.name] = ["read_only"]
            elif field.db_column in given or not _is_storable(value):
                errors[field.name] = ["invalid_value"]
            else:
                try:
                    given[field.db_column] = self._prepare_value(field, value)
                except ValueError:
                    errors[field.name] = ["invalid_value"]
        if errors:
            raise PageAppError("invalid", fields=errors)
        if not given:
            return {}

        serializer_class = get_row_serializer_class(
            table.table.get_model(),
            field_ids={int(name.removeprefix("field_")) for name in given},
        )
        try:
            validated = validate_data(
                serializer_class, given, partial=True, return_validated=True
            )
        except RequestBodyValidationException as exc:
            raise PageAppError(
                "invalid", fields=self._field_messages(table, exc.detail)
            ) from exc
        return {name: value for name, value in validated.items() if name in given}

    def _prepare_value(self, field, value: Any) -> Any:
        """Accept what a page is told to send, and nothing that looks up more.

        A link normally also takes the linked row's name. That would let a page
        test names in a table it was not given, so only ids are taken.

        :raises ValueError: when the value cannot be used.
        """

        field_type = field_type_registry.get_by_model(field).type
        if field_type == "single_select" and value is not None:
            return self._option_value(field, value)
        if field_type == "multiple_select" and value is not None:
            if not isinstance(value, list):
                raise ValueError()
            return [self._option_value(field, item) for item in value]
        if field_type == "link_row" and value is not None:
            if not isinstance(value, list):
                raise ValueError()
            ids = [item.get("id") if isinstance(item, dict) else item for item in value]
            if not all(
                isinstance(item, int) and not isinstance(item, bool) for item in ids
            ):
                raise ValueError()
            ids = list(dict.fromkeys(ids))
            linked = field.link_row_table.get_model(field_ids=[]).objects
            if linked.filter(id__in=ids).count() != len(ids):
                raise ValueError()
            return ids
        return value

    def _option_value(self, field, value: Any) -> int:
        if isinstance(value, dict):
            value = value.get("id")
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError()
        option_id = self._option_id(field, value)
        if option_id is None:
            raise ValueError()
        return option_id

    def _field_messages(self, table: AppTable, detail: Any) -> dict:
        """The messages by field name, whatever depth the serializer put them at."""

        def texts(value: Any) -> list[str]:
            if isinstance(value, dict):
                if "error" in value:
                    return [str(value["error"])]
                return [text for item in value.values() for text in texts(item)]
            if isinstance(value, (list, tuple)):
                return [text for item in value for text in texts(item)]
            return [str(value)]

        messages = {}
        inner = detail.get("detail", detail) if isinstance(detail, dict) else {}
        for name, value in inner.items() if isinstance(inner, dict) else []:
            field = self._find_field(table, name)
            if field is not None:
                messages[field.name] = list(dict.fromkeys(texts(value)))[:5]
        return messages
