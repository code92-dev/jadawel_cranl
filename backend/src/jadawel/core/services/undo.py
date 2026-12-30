import json
from typing import Any, Callable, Dict, Optional, Tuple

from django.core.exceptions import FieldDoesNotExist
from django.db.models import ForeignKey

from arabase.sealing import Sealer
from jadawel.core.action.exceptions import ValuesChangedSinceAction
from jadawel.core.encoders import JSONEncoderSupportingDataClasses
from jadawel.core.services.handler import ServiceHandler
from jadawel.core.services.models import Service
from jadawel.core.services.registries import ServiceType
from jadawel.core.services.utils import only_references_data

SEALED_KEY = "_sealed"

_sealer = Sealer("jadawel.core.services.undo", "service-undo-values")


class ServiceUndoHandler:
    """
    Reads the configuration of a service before and after a change, and puts it back.
    The exported values can be stored in an action, as long as they went through `seal`:
    what somebody typed in a sensitive field, like the token in an HTTP header, must
    not be readable in the action log.
    """

    def export_values(self, service: Service) -> Dict[str, Any]:
        """
        Returns everything that can be configured, named like in the API.
        """

        # The given instance can hold relations from before the change.
        service = ServiceHandler().get_service(service.id).specific
        service_type = service.get_type()

        values = {"integration_id": service.integration_id}
        for name in service_type.allowed_fields:
            try:
                field = service._meta.get_field(name)
            except FieldDoesNotExist:
                continue
            key = field.attname if isinstance(field, ForeignKey) else name
            values[key] = getattr(service, key)

        for name, fields in service_type.get_undo_relations().items():
            values[name] = [
                {field: getattr(row, field) for field in fields}
                for row in getattr(service, name).all()
            ]
        return json.loads(json.dumps(values, cls=JSONEncoderSupportingDataClasses))

    def get_changed_values(
        self, before: Dict[str, Any], after: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Keeps the values that differ, so that undoing a change leaves the changes of
        others to the same service alone.
        """

        changed = [key for key in after if before.get(key) != after[key]]
        return {key: before.get(key) for key in changed}, {
            key: after[key] for key in changed
        }

    def seal(self, service_type: ServiceType, values: Dict[str, Any]) -> Dict[str, Any]:
        """
        Encrypts the values of the sensitive fields, unless they only point at data.
        """

        def seal_value(value):
            if value is None or only_references_data(value):
                return value
            return {SEALED_KEY: _sealer.seal(json.dumps(value))}

        return self._map_sensitive_values(service_type, values, seal_value)

    def unseal(
        self, service_type: ServiceType, values: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        The opposite of `seal`. A value that can't be read anymore, because the secret
        key of the installation changed, comes back empty and has to be typed again.
        """

        def unseal_value(value):
            if not isinstance(value, dict) or SEALED_KEY not in value:
                return value
            unsealed = _sealer.unseal(value[SEALED_KEY])
            return "" if unsealed is None else json.loads(unsealed)

        return self._map_sensitive_values(service_type, values, unseal_value)

    def _map_sensitive_values(
        self,
        service_type: ServiceType,
        values: Dict[str, Any],
        change: Callable[[Any], Any],
    ) -> Dict[str, Any]:
        mapped = dict(values)
        for name in service_type.sensitive_fields:
            if name not in mapped:
                continue
            if name in service_type.get_undo_relations():
                mapped[name] = [
                    {**row, "value": change(row["value"])} for row in mapped[name] or []
                ]
            else:
                mapped[name] = change(mapped[name])
        return mapped

    def check_relations_unchanged(self, service: Optional[Service], expected):
        """
        The rows of a relation are put back all at once. So that can't be done if
        somebody else changed them after the action, which would undo their work too.

        :param service: The service as it is now.
        :param expected: The sealed values the action left behind.
        :raises ValuesChangedSinceAction: If the current rows are different.
        """

        if service is None:
            return

        service = ServiceHandler().get_service(service.id).specific
        service_type = service.get_type()
        names = [n for n in service_type.get_undo_relations() if n in (expected or {})]
        if not names:
            return

        # Rows that disappeared together with their field are not a change.
        expected_rows, current_rows = [
            service_type.prepare_undo_relations(
                service, {name: values[name] or [] for name in names}
            )
            for values in (expected, self.export_values(service))
        ]
        if not self._matches(expected_rows, current_rows):
            raise ValuesChangedSinceAction()

    def _matches(self, expected: Any, current: Any) -> bool:
        if isinstance(expected, dict) and SEALED_KEY in expected:
            unsealed = _sealer.unseal(expected[SEALED_KEY])
            # There is nothing to compare with if it can't be read anymore.
            return unsealed is None or json.loads(unsealed) == current
        if isinstance(expected, dict) and isinstance(current, dict):
            return expected.keys() == current.keys() and all(
                self._matches(expected[key], current[key]) for key in expected
            )
        if isinstance(expected, list) and isinstance(current, list):
            return len(expected) == len(current) and all(
                map(self._matches, expected, current)
            )
        return expected == current

    def split_relations(
        self, service_type: ServiceType, values: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Separates the values that are set on the service itself from those of its
        related rows. The latter are written by `apply_relations`, once the service has
        its table back: changing the table removes them.
        """

        names = service_type.get_undo_relations()
        return (
            {key: value for key, value in values.items() if key not in names},
            {key: value or [] for key, value in values.items() if key in names},
        )

    def apply_relations(
        self, service: Optional[Service], relations: Dict[str, Any]
    ) -> Optional[Service]:
        """
        Writes the related rows, like filters and headers.

        :return: The service as it is now.
        """

        if service is None or not relations:
            return service

        service = ServiceHandler().get_service(service.id).specific
        service_type = service.get_type()
        service_type.after_update(
            service, service_type.prepare_undo_relations(service, relations), {}
        )
        return ServiceHandler().get_service(service.id).specific
