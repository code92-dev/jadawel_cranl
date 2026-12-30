class ServiceDoesNotExist(Exception):
    """Raised when trying to get a service that doesn't exist."""


class ServiceTypeDoesNotExist(Exception):
    """Raised when trying to use non-existing service type."""


class DispatchException(Exception):
    """Base class for all dispatch exception"""


class UnexpectedDispatchException(DispatchException):
    """Raised when trying to dispatch a service and an unexpected error happens."""


class RuntimeDispatchException(UnexpectedDispatchException):
    """
    Raised when the dispatch failed for a reason outside its configuration and a
    later attempt may succeed: the remote could not be reached, dropped the
    connection or was busy. An automation retries these, and only these, when the
    failed node asks for it. So it must only be raised where the failure is known
    to be a passing one, never from a catch-all branch.
    """


class ServiceImproperlyConfiguredDispatchException(DispatchException):
    """Raised when trying to dispatch a service that is not fully configured."""


class RemoteBusyDispatchException(
    ServiceImproperlyConfiguredDispatchException, RuntimeDispatchException
):
    """
    Raised when the remote was reached and asked for the request to be repeated
    later, because of a rate limit. It is reported like any other refusal of that
    remote, but a retry is expected to help.
    """


class RemoteUnreachableDispatchException(
    ServiceImproperlyConfiguredDispatchException, RuntimeDispatchException
):
    """
    Raised when the remote couldn't be reached at the configured address. The address
    can be wrong, so it's reported as such, but the remote can also be down for a
    moment, so a retry can help.
    """


class InvalidContextDispatchException(DispatchException):
    """
    Raised when trying to dispatch a service and the dispatch context is invalid.
    """


class InvalidContextContentDispatchException(DispatchException):
    """
    Raised when trying to dispatch a service and the dispatch context payload
    is invalid.
    """


class DoesNotExist(Exception):
    """Raised when calling a service dispatch method and nothing is found."""


class InvalidServiceTypeDispatchSource(Exception):
    """
    Raised when a `DataSource` or `BuilderWorkflowAction` is created or updated,
    and the `ServiceType` that is referenced is not valid for that dispatch-able source.
    """


class ServiceFilterPropertyDoesNotExist(Exception):
    """Raised when trying to dispatch a filter property that doesn't exist."""


class ServiceSortPropertyDoesNotExist(Exception):
    """Raised when trying to dispatch a sort property that doesn't exist."""


class TriggerServiceNotDispatchable(DispatchException):
    """When the trigger can't be immediately dispatched and needs an event to happens"""
