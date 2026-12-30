from unittest.mock import Mock

import pytest

from jadawel.core.user_sources.registries import UserSourceType
from jadawel.core.utils import MirrorDict


@pytest.mark.parametrize(
    "id_mapping,expected",
    [
        ({"integrations": {42: 7}}, 7),
        ({"integrations": MirrorDict()}, 42),
        # An integration in the trash is not part of the export.
        ({"integrations": {1: 2}}, None),
        ({}, None),
    ],
)
def test_import_without_the_integration(id_mapping, expected):
    imported = UserSourceType.deserialize_property(
        Mock(), "integration_id", 42, id_mapping
    )

    assert imported == expected
