from rest_framework.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_403_FORBIDDEN,
    HTTP_409_CONFLICT,
)

ERROR_MCP_CONSENT_IMPERSONATED = (
    "ERROR_MCP_CONSENT_IMPERSONATED",
    HTTP_403_FORBIDDEN,
    "Only the person themselves can let an app in, not a staff member who is signed "
    "in as them.",
)

ERROR_MCP_TOOLS_NOT_AVAILABLE = (
    "ERROR_MCP_TOOLS_NOT_AVAILABLE",
    HTTP_400_BAD_REQUEST,
    "{e}",
)

ERROR_MCP_CONNECTION_CHANGED = (
    "ERROR_MCP_CONNECTION_CHANGED",
    HTTP_409_CONFLICT,
    "This connection was added or removed since the page was opened. Reload the page "
    "and check it again.",
)

ERROR_MCP_CONNECTION_NEEDS_REVIEW = (
    "ERROR_MCP_CONNECTION_NEEDS_REVIEW",
    HTTP_409_CONFLICT,
    "The protected fields of this connection have to be reviewed in the settings "
    "before the app can sign in again.",
)
