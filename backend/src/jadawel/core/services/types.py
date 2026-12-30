from dataclasses import dataclass, field
from datetime import datetime
from typing import NamedTuple, NewType, Optional, TypedDict, TypeVar

from jadawel.core.formula.runtime_formula_context import RuntimeFormulaContext
from jadawel.core.formula.types import JadawelFormulaObject
from jadawel.core.services.models import Service


class ServiceDict(TypedDict):
    id: int
    integration_id: int
    type: str
    sample_data: dict


class ServiceFilterDict(TypedDict):
    id: Optional[int]
    service: int
    type: str
    value: str


class ServiceSortDict(TypedDict):
    id: Optional[int]
    service: int
    field: int
    order: str


@dataclass
class PendingDispatch:
    """
    Part of the `DispatchResult` of a service that has to go on later, e.g. because it
    waits. Whoever runs the service must store this, free the worker, and call
    `ServiceType.resume_dispatch()` once `resume_at` has passed. Only the automation
    runner supports it.
    """

    resume_at: datetime
    # JSON-serializable data that is given back to `resume_dispatch()`.
    state: dict = field(default_factory=dict)


@dataclass
class DispatchResult:
    data: dict = field(default_factory=dict)
    status: int = 200
    output_uid: str = ""
    # Set when the service isn't finished yet. Fields with `sample_data: False` tell
    # the runner what to do and aren't part of the data the service returns.
    pending: Optional[PendingDispatch] = field(
        default=None, metadata={"sample_data": False}
    )
    # The service to go on with instead of the one that follows.
    destination_service_id: Optional[int] = field(
        default=None, metadata={"sample_data": False}
    )


@dataclass
class UpdatedService:
    service: Service
    original_service_values: dict[str, any]
    new_service_values: dict[str, any]


class FormulaToResolve(NamedTuple):
    key: str
    formula: JadawelFormulaObject
    ensurer: callable
    label: str


ServiceDictSubClass = TypeVar("ServiceDictSubClass", bound="ServiceDict")

ServiceFilterDictSubClass = TypeVar(
    "ServiceFilterDictSubClass", bound="ServiceFilterDict"
)

ServiceSortDictSubClass = TypeVar("ServiceSortDictSubClass", bound="ServiceSortDict")

ServiceSubClass = TypeVar("ServiceSubClass", bound="Service")

ServiceForUpdate = NewType("ServiceForUpdate", Service)

RuntimeFormulaContextSubClass = TypeVar(
    "RuntimeFormulaContextSubClass", bound=RuntimeFormulaContext
)
