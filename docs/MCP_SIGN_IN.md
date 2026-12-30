# Connecting an AI app by signing in

Every AI app connects to the same address:

```
https://<your Jadawel>/mcp
```

The address holds no secret. The app opens Jadawel in the browser, the person signs
in as usual (two-factor included), sees which app is asking, picks one workspace and
what the app may do, and presses **Allow**. Settings → MCP server shows the exact
address and every connected assistant.

The older addresses with a key (`/mcp/<key>/sse`) keep working, with no end date. They
are listed below the connected assistants. Anyone who has such an address has access,
so prefer signing in.

## Setting up an app

| App | Steps |
|---|---|
| Claude (web, desktop, phone) | Settings → Connectors → add a custom connector with the address. |
| Claude Code | `claude mcp add --transport http jadawel https://<your Jadawel>/mcp`, then `/mcp` to sign in. |
| ChatGPT | Turn on developer mode for connectors in the settings, create a connector with the address, choose OAuth. |
| Cursor | Add `{"mcpServers": {"jadawel": {"url": "https://<your Jadawel>/mcp"}}}` to `mcp.json`, then press Connect. |
| Labib | See below. |

The menus of these apps change; what matters is a remote MCP server of the type
Streamable HTTP with this address, and OAuth when the app asks how to sign in.

### Labib, and any desktop app

Use an MCP client library with OAuth support, give it the address above, and:

- open the sign-in page in the person's own browser, not in a window of the app: the
  consent page refuses to be shown inside another page;
- wait for the answer on a loopback address such as `http://127.0.0.1:<port>/callback`.
  The port may differ each time. An own scheme such as `labib://` is not accepted;
- register as a public client (no client secret). PKCE with `S256` is required;
- keep the tokens in the system's key store, and replace the refresh token with the new
  one after every refresh. An old refresh token that is used again ends the sign-in;
- on `401`, refresh once; on `invalid_grant`, ask the person to sign in again.

A new provider object of the official Python client that is restored from storage does
not look up the token address again and refreshes at the wrong one (`/token`). Keep the
same object, or let it sign in again.

## What a connection may do

One connection is one app in one workspace of one person. It is stored as an
`MCPEndpoint` without a key, so protected fields, page drafts and the audit log treat it
like any other endpoint.

- **It never sees more than the person.** Each call checks again that the account is
  active and still a member of the workspace. Guests and table access apply unchanged.
- **Tools.** Reading is chosen in advance, changing and deleting are not. A tool that was
  not chosen is refused, not only hidden, and a tool added to Jadawel later stays off for
  existing connections. The choice can be changed in the settings.
- **Protected fields.** The fields to protect are chosen on the consent page and can be
  changed per connection in the settings. A new connection where nothing is protected
  can read every value the person can see. That is the same as for a new key address;
  the page says so and asks for a confirmation, which the server requires too. When
  the state of the protection is unknown or paused, calls are refused.
- **Signing in again** keeps the workspace, tools and protected fields of the connection.
  The page names the protected fields. A paused connection is only turned on again when
  the person confirms that too.
- **Disconnecting** deletes the connection and its tokens. The next call is refused.
  Changing the password signs every app out; the connections stay, and the apps have to
  sign in again. Leaving a workspace ends its connections the same way.

## How it is protected

- Authorization code with PKCE (`S256`), exact redirect addresses (`https`, or `http` to
  the same computer), tokens bound to `/mcp`.
- Access tokens last 1 hour. Refresh tokens change on every use and end after 30 days
  without use. Only hashes are stored.
- The consent page may not be framed, and its answer needs the person's own token, which a
  browser never sends for another site.
- Apps describe themselves in a document at an `https` address (CIMD) or by registering
  (DCR). The document is only fetched through the guarded client that refuses private
  addresses, and never from an address of this Jadawel or of an app published with it:
  otherwise a published workflow could present an app as Jadawel itself. The page shows the host the details come from, or says that the maker could
  not be checked. Neither means the app can be trusted.
- A staff member who is signed in as someone else can't let an app in: it would keep its
  access after they left the account.
- The open addresses are limited per client IP. Behind another proxy or a hosting edge
  that needs `JADAWEL_CADDY_TRUSTED_PROXIES`, see `docs/CONFIGURATION.md` and, for CranL,
  `docs/DEPLOY_CRANL.md`. A code or refresh token sent by the app it belongs to has its
  own limit, so others can't use it up. The token addresses never fetch an app's
  document; only starting a sign-in does.

## Undoing what an app did

An app can take back its own changes with the tools `undo` and `redo`. They work the
same for a connection by sign-in and for an older address with a key, because the
history belongs to the endpoint row.

- An app reaches only what its own connection changed: not the person's work in the
  browser, not another connection's, not another workspace's.
- Everything one tool call changed is undone together, or nothing is.
- `undo` with `skip` leaves the latest changes in place and undoes the one before them.
  The app can't undo the skipped ones any more, the person still can.
- What the person undid in the settings can't be redone by the app.
- Changes can be undone for about two hours (`MINUTES_UNTIL_ACTION_CLEANED_UP`).
- `undo` and `redo` have their own group in the tool list. An app that may only read
  doesn't get them, and a change is only replayed when the connection may still use a
  tool that makes it.

Undo is refused, and nothing changes, when:

- somebody changed the same data afterwards. For created rows any cell counts; for
  changed rows only the cells the app wrote; for a changed field type and a deleted
  field or table any row of the table. An undo in the browser counts as a change too.
  The browser's own undo overwrites such work, an app's undo doesn't;
- a newer change of the same field by the same app is still in effect;
- the person lost the permission, or the item no longer exists;
- the change touches a field that is protected on this connection now, even if it was
  protected only later.

The answer names what was changed by id and never contains a cell value.

These changes can't be undone, and the tool's answer says so right away:

- creating or changing rows in a table that has protected fields, because the undo
  history would keep the values. The row history has no entry for them either, so an
  earlier value is gone; rows the app added can be deleted by hand;
- a page draft that waits for approval, and a change over an approved page.

The person sees the latest changes of each connection under **Settings → MCP server →
Recent changes** and can undo or redo them there, also when the app may not any more
and also a change that isn't the latest. The same refusals apply.

## Running it

Nothing has to be set. Optional settings: `docs/CONFIGURATION.md`, "MCP sign-in".

- `JADAWEL_PUBLIC_URL` (or `PUBLIC_BACKEND_URL`) must be the address people use. It is the
  identity of the sign-in; after changing it every app has to connect again. Claude and
  ChatGPT on the web need it to be public and `https`.
- The proxy sends these to the backend, `/mcp` to the ASGI one: `/mcp`, `/mcp/*`,
  `/oauth/*`, `/.well-known/oauth-authorization-server` and
  `/.well-known/oauth-protected-resource`, both also with `/mcp` behind them.
  `/mcp-authorize` is a page of the web-frontend. The `Caddyfile` (also used by the
  all-in-one image) and the examples in `deploy/` do this. In local development apps
  connect to the backend directly: `http://localhost:8000/mcp`.
- The server fetches the CIMD documents directly over `https`. Where that is not possible,
  set `JADAWEL_MCP_OAUTH_CIMD_ENABLED=false`; the apps then register themselves.

Going back to a version without the sign-in is safe for deleting users: that version does
not know the sign-in's tables, so the database removes the rows itself (migration
`core.0122`). Leave the migrations in place when going back.

Check after a deploy:

```
curl -i -X POST https://<your Jadawel>/mcp        # 401 with a WWW-Authenticate header
curl https://<your Jadawel>/.well-known/oauth-protected-resource/mcp
```

## In the code

| Part | Where |
|---|---|
| Sign-in server, tokens, metadata | `backend/src/jadawel/core/mcp/oauth/`, `core/mcp/auth.py` |
| `/mcp` | `backend/src/jadawel/core/mcp/__init__.py` |
| Consent and connections API | `backend/src/arabase/api/mcp_oauth/`, `backend/src/arabase/mcp/connections/` |
| Names and groups of the tools | `backend/src/arabase/mcp/tool_catalog.py`, and `mcpToolPicker` in the translations. Add every new tool to both. |
| Undo and redo | `backend/src/arabase/mcp/undo/`. A new kind of change needs a guard in `_GUARDS` and its tools in `_TOOLS` (`guards.py`); without them it can't be undone. |
| Recent changes in the settings | `backend/src/arabase/api/mcp_protection/changes.py`, `McpRecentChanges.vue` |
| Consent page, settings | `web-frontend/modules/arabase/pages/mcpAuthorize.vue`, `mcp/components/McpConnections.vue` |
| End-to-end test with the official client | `backend/tests/arabase/mcp/sign_in/test_end_to_end.py` |

The sign-in server is ported from Baserow 3.0 (MIT part).
