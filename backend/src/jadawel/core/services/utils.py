import re
from enum import Enum
from typing import Any

from jadawel.core.formula.types import JADAWEL_FORMULA_MODE_RAW

# The sample data keys that describe the run of the service rather than its result.
SAMPLE_DATA_METADATA_KEYS = {"output_uid", "status", "destination_service_id"}

# A formula that is one reference to data, like `get('previous_node.1.body')`.
DATA_REFERENCE_REGEX = re.compile(r"""\s*get\(\s*(['"])\w+\.[^'"\\]+\1\s*\)\s*""")


def sanitize_sample_data(value: Any) -> Any:
    """
    Replaces the captured values with placeholders, but keeps the keys, types and shape
    because the schema of the service is generated from them.

    :param value: The sample data of a service.
    :return: The sample data without the captured values.
    """

    if isinstance(value, dict):
        if "_error" in value:
            return None
        return {
            key: (
                item
                if key in SAMPLE_DATA_METADATA_KEYS
                else _sanitize_sample_value(item)
            )
            for key, item in value.items()
        }
    return _sanitize_sample_value(value)


def _sanitize_sample_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize_sample_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_sample_value(item) for item in value]
    if isinstance(value, str):
        return "Example"
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 0
    if isinstance(value, float):
        return 0.0
    return None


def only_references_data(value: Any) -> bool:
    """
    :param value: A serialized property of a service.
    :return: Whether it's a formula that only points at data. It holds nothing of its
        own then, while any literal text could be a secret.
    """

    return (
        isinstance(value, dict)
        and value.get("mode") != JADAWEL_FORMULA_MODE_RAW
        and DATA_REFERENCE_REGEX.fullmatch(value.get("formula") or "") is not None
    )


class ServiceAdhocRefinements(Enum):
    """
    Enum class that represents the possible refinements that can be applied to adhoc
    filtering, sorting and searching of services.
    """

    FILTER = "FILTER"
    SORT = "SORT"
    SEARCH = "SEARCH"

    @classmethod
    def to_model_field(cls, refinement: "ServiceAdhocRefinements") -> str:
        value_to_model_field = {
            cls.FILTER: "filterable",
            cls.SORT: "sortable",
            cls.SEARCH: "searchable",
        }
        return value_to_model_field[refinement]
