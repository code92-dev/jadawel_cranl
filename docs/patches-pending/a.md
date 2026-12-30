| File | Change | Reason |
|------|--------|--------|
| `backend/pyproject.toml`, `backend/uv.lock` | Adds `django-oauth-toolkit==3.4.1` and `oauthlib>=4.0.1` | The sign-in server of `/mcp` (docs/MCP_SIGN_IN.md) |
| `backend/src/jadawel/config/settings/base.py` | `oauth2_provider` app, `OAUTH2_PROVIDER`, `MCP_*` addresses and the `JADAWEL_MCP_OAUTH_*` settings, queue of the clean-up task | Same |
| `backend/src/jadawel/config/asgi.py` | `/mcp` without a trailing slash also goes to the MCP application | The shared address is `/mcp` |
| `backend/src/jadawel/config/urls.py` | Includes `jadawel.core.mcp.oauth.urls` at the root | `/oauth/*` and the two `/.well-known/` documents |
| `backend/src/jadawel/core/mcp/__init__.py` | Stateless Streamable HTTP on `/mcp` with a token; a tool call checks `mcp_tool_registry.is_allowed` | One address for everyone; tools that were not chosen are refused |
| `backend/src/jadawel/core/mcp/models.py`, `core/migrations/0121_mcp_endpoint_oauth_grants.py` | `MCPEndpoint.key` may be empty; new `oauth_client_id` and `allowed_tools`; one connection per person, workspace and app | A connection made by signing in is an endpoint without a key |
| `backend/src/jadawel/core/mcp/registries.py` | A tool has a title, group, `read_only` and `destructive`; `get_enabled_tools`, `get_allowed_tools`, `is_allowed` | The person chooses the tools |
| `backend/src/jadawel/core/mcp/sse.py` | A client that disconnects while sending is not an error | Ported from Baserow |
| `backend/src/jadawel/core/apps.py`, `core/tasks.py` | Load the MCP receivers and the token clean-up task | Leaving a workspace, a new password or a deleted endpoint end the sign-in |
| `backend/src/jadawel/api/mcp/views.py` | The key endpoints API leaves out connections | A connection has no key and its own API |
| `backend/src/jadawel/test_utils/fixtures/mcp.py` | Fixtures for a connection | Tests |
| `web-frontend/modules/core/components/settings/McpEndpoint.vue` | No crash when the endpoint's workspace is not loaded | A key endpoint of a workspace the user left broke the settings page |
| `backend/src/jadawel/core/migrations/0122_mcp_oauth_user_delete_cascade.py` | `ON DELETE CASCADE` on the foreign keys from `oauth2_provider_*` to users | An older version doesn't know these tables and could not delete a user who signed an app in |
| `Caddyfile` | `/mcp`, `/oauth/*` and the two well-known documents go to the backend; `/mcp-authorize` may not be framed | The sign-in |
| `Caddyfile`, `docker-compose.yml`, `deploy/all-in-one/supervisor/default_jadawel_env.sh` | `JADAWEL_CADDY_TRUSTED_PROXIES` and `JADAWEL_CADDY_CLIENT_IP_HEADER`; the backend gets only the client's address in `X-Forwarded-For` | Behind a hosting edge every visitor shared one rate limit |
| `deploy/nginx/no-caddy/nginx.conf`, `deploy/apache/no-caddy/sub-domain.conf`, `deploy/helm/jadawel/templates/ingress.yaml` | Same routes; nginx also gets `/mcp/` and `/assistant/`, which were missing | Same |
| `docker-compose.yml`, `docker-compose.no-caddy.yml` | Pass the `JADAWEL_MCP_OAUTH_*` settings | Same |
