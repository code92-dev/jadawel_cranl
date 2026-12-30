from unittest.mock import patch

import pytest

from tests.jadawel.core.mcp.oauth.helpers import fake_cimd_fetch


@pytest.fixture(autouse=True)
def cimd_fetch():
    with patch(
        "jadawel.core.mcp.oauth.cimd.MCPMetadataFetcher.download", fake_cimd_fetch
    ):
        yield
