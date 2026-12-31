# Jadawel configuration

Environment variables introduced or changed by Jadawel. Variables inherited unchanged
from the upstream engine are documented inline in the `x-backend-variables` block of
`docker-compose.yml`.

Keep local overrides in `.env.local` — never commit secrets.

## Locale and direction

Jadawel is Arabic-first: the default locale drives both the UI language and the
`dir="rtl"` attribute on `<html>`. The backend and web-frontend each have their own
variable and the two should always be set together.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_DEFAULT_LOCALE` | The default locale assigned to newly created users and used as the fallback UI language. Must be one of the codes in `settings.LANGUAGES` (`ar`, `en`, `fr`, `nl`, `de`, `es`, `it`, `pl`, `ko`, `uk`). Set to `en` to bring the stack up in English/LTR. | `ar` |
| `NUXT_DEFAULT_LOCALE` | The web-frontend default UI locale, used before a user-specific language is known (for example on the login and signup screens). Drives `dir="rtl"` on `<html>`. Should mirror `JADAWEL_DEFAULT_LOCALE`; set both to `en` for English/LTR. | `ar` |

> The `BASEROW_` prefix is retained because the underlying engine reads these names
> directly. Renaming the prefix would require touching every deployment recipe and the
> container entrypoints, so it is deliberately left alone.

## Security and rate limiting

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_ENABLE_SECURE_PROXY_SSL_HEADER` | Tells Django it sits behind a TLS-terminating proxy. Also switches on `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` and HSTS. Leave it on for any deployment reached over HTTPS; turn it off only for plain-HTTP local work. | `yes` |
| `JADAWEL_NUM_PROXIES` | How many reverse proxies rewrite `X-Forwarded-For` in front of the app. This is what makes per-client rate limiting countable: unset, DRF keys throttles on the whole forwarded header, which the caller controls, so a limit can be bypassed by varying it. | `1` |
| `JADAWEL_SECURE_HSTS_SECONDS` | `Strict-Transport-Security` max-age. Only applied when the proxy header above is enabled. | `31536000` |
| `JADAWEL_SECURE_HSTS_INCLUDE_SUBDOMAINS` | Adds `includeSubDomains` to HSTS. | `true` |
| `JADAWEL_SECURE_HSTS_PRELOAD` | Adds `preload` to HSTS. Do not enable until you intend to submit the domain. | off |
| `JADAWEL_CONTACT_FORM_RATE` | DRF rate for the public contact endpoint, e.g. `5/hour`. An unparseable value is ignored with a warning rather than failing every request. | `5/hour` |
| `JADAWEL_DASHBOARD_AUTH_RATE` | DRF rate for guessing a public dashboard's share password, keyed per link and caller. | `10/hour` |
| `JADAWEL_SEND_RESET_PASSWORD_EMAIL_RATE_LIMIT` | Password reset emails sent to one address, e.g. `5/h` (`s`, `m` or `h`). Requests above it get the normal answer but no email. | `5/h` |
| `JADAWEL_DASHBOARD_SHARE_TOKEN_HOURS` | How long the token issued after entering a share password stays valid. | `168` |
| `JADAWEL_PAGE_VIEW_EXTERNAL_HOSTS` | Comma-separated CDN origins a Page view may load scripts, styles and fonts from, and only when that view has `allow_external_resources` turned on. Never widens `connect-src`, so a page still cannot send its rows anywhere. See `docs/PAGE_VIEW.md`. | jsDelivr, unpkg, cdnjs, Google Fonts |
| `JADAWEL_SANAD_MONTHLY_TURN_LIMIT` | Messages Sanad answers per workspace per calendar month (UTC), for workspaces without their own limit. Read at call time; empty, `0` or not a number means no limit. See `docs/SANAD_AI_ASSISTANT.md#budget`. | unlimited |
| `JADAWEL_SANAD_MONTHLY_TOKEN_LIMIT` | Model tokens (input plus output) Sanad may use per workspace per calendar month, for workspaces without their own limit. Same rules as above. | unlimited |

### MCP sign-in

How AI apps sign in to `/mcp`. Nothing has to be set. See `docs/MCP_SIGN_IN.md`.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_MCP_OAUTH_CIMD_ENABLED` | Accepts apps that describe themselves in a document at an `https` address, which the server fetches. Turn it off when the server cannot reach the internet; those apps then register themselves. | `true` |
| `JADAWEL_MCP_OAUTH_CIMD_ALLOWED_HOSTS` | Comma-separated hosts such documents may come from, or `*` for any public host. | `*` |
| `JADAWEL_MCP_OAUTH_DCR_ENABLED` | Accepts apps that register themselves. Cursor and most desktop apps need it. | `true` |
| `JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS` | Failed token requests, comma-separated (`s`, `m` or `h`), or `off`. A code or refresh token that exists, sent by the app it belongs to, counts by itself, everything else per client IP, so the failures of others never block a valid one. The client IP needs `JADAWEL_NUM_PROXIES` and, behind another proxy, `JADAWEL_CADDY_TRUSTED_PROXIES`. | `30/m,300/h` |
| `JADAWEL_MCP_OAUTH_AUTHORIZE_RATE_LIMITS` | Sign-in requests per client IP, same format. | `30/m,300/h` |
| `JADAWEL_MCP_OAUTH_REGISTRATION_RATE_LIMITS` | App registrations per client IP, same format. | `10/m,60/h` |

### Labib

One account for Labib and Jadawel, and connecting Labib in one step. See
`docs/LABIB_ACCOUNT.md`.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_LABIB_PUBLIC_KEY` | The public half of the key Labib's server signs with, as 64 hex digits. Empty turns this off. | empty |
| `JADAWEL_LABIB_URL` | Where Labib's web app is. Its sign-in requests may come back to this address. | `https://run.labib.bot` |

### Outgoing email

How emails wait and are sent is described in `docs/EMAIL_SETUP.md#how-emails-are-sent`.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_MAX_EMAILS_PER_MINUTE` | How many emails all workers together send in any 60 seconds. Set it to what your mail service allows. `0` means no limit. Emails that an automation sends itself don't count. | `50` |

`CELERY_EMAIL_CHUNK_SIZE` no longer does anything and can be removed.

### MCP protected fields

These settings are backend-only. Never expose the Redis credential or fingerprint
keyring through Nuxt, API output, logs, or MCP model configuration.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_MCP_PROTECTION_VAULT` | Where MCP mask tokens are kept: `database` (PostgreSQL, works on every deployment with no extra service), `redis` (the dedicated Redis below), or `auto` (Redis when `JADAWEL_MCP_PROTECTION_REDIS_URL` is set or shared Redis is allowed, otherwise the database). | `auto` |
| `JADAWEL_MCP_PROTECTION_REDIS_URL` | Dedicated Redis URL for the digest-only 24-hour mask-token vault. Optional: without it the vault lives in PostgreSQL. | — |
| `JADAWEL_MCP_PROTECTION_FINGERPRINT_KEYS` | JSON object mapping short key IDs to base64-encoded 32-byte HMAC keys. Retain previous verification keys for at least 24 hours during rotation. When empty, a dedicated key is derived from `SECRET_KEY`; it is never stored in the database, and rotating `SECRET_KEY` revokes outstanding tokens. | `{}` |
| `JADAWEL_MCP_PROTECTION_ACTIVE_KEY_ID` | Key ID from the fingerprint keyring used for new mask tokens. | — |
| `JADAWEL_MCP_PROTECTION_ALLOW_SHARED_REDIS` | Allows the vault to fall back to `REDIS_URL`. Use only for tests or local development; keep disabled in production. | `false` |
| `JADAWEL_MCP_PROTECTION_REDIS_MEM_LIMIT` | Container memory limit for the dedicated protection Redis service in Compose. The service itself is capped at 128 MiB with `noeviction`. | `256m` |

## Automations

Carried over from Baserow 2.4 (`docs/UPSTREAM_2_4_PORT.md`).

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_AUTOMATION_WORKFLOW_RESPONSE_TIMEOUT_MAX_SECONDS` | Upper bound for an HTTP trigger's "Wait for workflow response" timeout. The web request is held open while the run reaches its Response step, so a long wait ties up a web worker; and with the single Celery worker this deployment runs, a busy worker makes the caller wait or time out (`504`). Read by both the backend and the web-frontend. | `20` |
| `JADAWEL_AUTOMATION_WAIT_MAX_SECONDS` | The longest a "Wait" step can wait, in seconds. A waiting run takes no worker. All the waits of a run also count for `JADAWEL_AUTOMATION_WORKFLOW_TIMEOUT_HOURS`, the time a whole run may take. Read by both the backend and the web-frontend. | `21600` (6 hours) |

Limits of the automation steps:

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_AUTOMATION_MAX_JUMPS_PER_RUN` | How often the "Go back to a step" steps of a single run can go back, all together. After that the run is stopped with an error, so a condition that never becomes false can't keep the worker busy. Read by both the backend and the web-frontend. | `200` |
| `JADAWEL_AUTOMATION_MAX_CHAIN_LENGTH` | How many runs can start each other in a chain, by starting another workflow or by changing a row that a workflow listens to. The next one is not started, and its history says why. A workflow that is slow but works can need a long chain, for example one that goes on with the next row each time. Read by both the backend and the web-frontend. | `30` |
| `JADAWEL_AUTOMATION_MAX_ROWS_PER_STEP` | How many rows an "Add many rows" or "Update many rows" step can save at once. With more, nothing is saved and the history says why. A higher number takes more memory and holds a worker for longer: 200 rows take about 2 seconds. Read by both the backend and the web-frontend. | `200` |

### Inbound email (the "When an email arrives" trigger)

The trigger gives each workflow its own address, `<token>@<domain>`. Mail reaches
it through a bundled [mox](https://www.xmox.nl/) receiver, which accepts SMTP on
port 25 and posts each message to the backend's inbound-email webhook. The trigger
stays hidden, and the receiver idles, until the domain, the webhook secret and the
receiver URL are all set.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_INBOUND_EMAIL_DOMAIN` | Domain addresses are generated under. Its MX record must point at the host running the receiver. | — |
| `JADAWEL_INBOUND_EMAIL_WEBHOOK_SECRET` | Shared secret the receiver sends with every webhook. Requests without it are refused. | — |
| `JADAWEL_INBOUND_EMAIL_RECEIVER_URL` | Where the backend reaches the receiver's web API to delete each message after hand-over (mox keeps every message otherwise). Set automatically in the all-in-one image. | `http://localhost:8880` (all-in-one) |
| `JADAWEL_INBOUND_EMAIL_RECEIVER_PASSWORD` | Password for that web API. Empty reuses the webhook secret. | webhook secret |
| `JADAWEL_INBOUND_EMAIL_MAX_MESSAGE_SIZE_MB` | Largest email the receiver accepts; shown next to the address. | `25` |

The all-in-one image starts the receiver under supervisor once the domain and secret
are set, and exposes port 25. **CranL routes HTTP only**, so on the current
deployment the receiver cannot be reached by sending mail servers: running the
trigger there needs the receiver on a host that accepts inbound SMTP (any VPS with
port 25 open), pointed at the app's webhook with `JADAWEL_INBOUND_EMAIL_WEBHOOK_URL`.
The remaining receiver knobs (`JADAWEL_INBOUND_EMAIL_SMTP_HOSTNAME`, `_TLS_*`,
`_WEBAPI_*`) are read by `backend/docker/generate-mox-config.sh`; see the
`email-receiver` service in `docker-compose.yml`.

## Database backups

Read by `arabase.backup` and the `arabase.tasks.backup_database` Celery task. All of
these must be present in the `x-backend-variables` block of the compose file, or the
backend and `celery-beat` containers never see them and the job silently does nothing.
See `docs/BACKUP_RESTORE.md` for the full procedure.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_BACKUP_ENABLED` | Master switch. Off means the scheduled task is never registered. | off |
| `JADAWEL_BACKUP_S3_BUCKET` | Destination bucket. Required. | — |
| `JADAWEL_BACKUP_S3_PREFIX` | Key prefix. **Must not be empty**: retention lists and deletes under this prefix, so an empty one means the whole bucket. Validation rejects it. | `postgres/` |
| `JADAWEL_BACKUP_S3_ENDPOINT_URL` | For S3-compatible providers. | AWS |
| `JADAWEL_BACKUP_S3_REGION` | Bucket region. | — |
| `JADAWEL_BACKUP_S3_ACCESS_KEY_ID` | Required. Keep separate from the `AWS_*` user-file credentials — the media bucket is public-read. | — |
| `JADAWEL_BACKUP_S3_SECRET_ACCESS_KEY` | Required. | — |
| `JADAWEL_BACKUP_S3_SSE` | Server-side encryption header, e.g. `AES256`. Empty disables it. | off |
| `JADAWEL_BACKUP_S3_ACL` | Canned ACL sent with each upload. Leave empty: R2 has no object ACLs, and an AWS bucket created since April 2023 rejects the header. An object is private without it. | off |
| `JADAWEL_BACKUP_RETENTION_DAYS` | Age after which a backup is deleted. Only objects named `jadawel-<timestamp>.dump` are ever removed. | `14` |
| `JADAWEL_BACKUP_CRONTAB` | Schedule. Default is 23:00 UTC = 02:00 Riyadh. | `0 23 * * *` |
| `JADAWEL_BACKUP_TIMEOUT_SECONDS` | pg_dump timeout. The Celery soft limit is derived from this. | `3600` |
| `JADAWEL_BACKUP_INCLUDE_MEDIA` | Archive user-uploaded files alongside the dump, stamped with the same timestamp so the two restore together. Defaults on unless `AWS_STORAGE_BUCKET_NAME` is set, in which case the files are already in object storage. | on |

## Resource limits

Every compose service takes a `mem_limit` from an env var so caps can be matched to the
host without editing the compose file: `JADAWEL_BACKEND_MEM_LIMIT` (`1g`),
`JADAWEL_WEB_FRONTEND_MEM_LIMIT` (`768m`), `JADAWEL_CELERY_MEM_LIMIT` (`768m`),
`JADAWEL_CELERY_EXPORT_MEM_LIMIT` (`768m`), `JADAWEL_CELERY_BEAT_MEM_LIMIT` (`384m`),
`JADAWEL_DB_MEM_LIMIT` (`1g`), `JADAWEL_REDIS_MEM_LIMIT` (`256m`),
`JADAWEL_CADDY_MEM_LIMIT` (`192m`), `JADAWEL_FIXER_MEM_LIMIT` (`64m`).

Production frontend images use Nitro's Node cluster preset with
`NITRO_CLUSTER_WORKERS=1` by default. Keep the worker count explicitly bounded in
containers: raising it can improve SSR throughput, but each worker loads a complete
copy of the Nuxt server bundle. The CranL deployment copy explicitly uses `2`; raise it
only after measuring both steady-state memory and p95 document latency.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_IMPORT_ARCHIVE_MAX_UNCOMPRESSED_SIZE_MB` | Maximum combined expanded size of every entry in a workspace import ZIP. Archives over this limit are rejected before any entry is parsed or extracted. Raise it only when the storage and worker limits can safely handle larger exports. | `1024` |
| `JADAWEL_IMPORT_ARCHIVE_MAX_JSON_SIZE_MB` | Maximum expanded size of an application-data JSON entry. The manifest has a stricter built-in 8 MiB ceiling. | `64` |
| `JADAWEL_FORMULA_RANGE_MAX_ITEMS` | Maximum number of items the `range()` formula function may generate. The same value is exposed to the browser as `NUXT_PUBLIC_JADAWEL_FORMULA_RANGE_MAX_ITEMS`; both sides must stay in sync or the backend rejects a range the frontend accepted (or vice versa). | `10000` |

### Reverse proxy (Caddy)

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_CADDY_MAX_HEADER_SIZE` | Largest request line plus headers Caddy accepts, for example `128KiB`. Longer requests get a `431`. Links that carry many view filters need more than Caddy's own default of about 16 KiB. | `64KiB` |
| `JADAWEL_CADDY_GLOBAL_CONF` | Extra text for the Caddyfile's global options block. If it holds a `servers {` block without an address, the size above no longer applies: add `max_header_size`, and behind another proxy also `trusted_proxies`, `trusted_proxies_strict` and `client_ip_headers`, to that block yourself. A block with an address, such as `servers :443 {`, takes over for that address only. | — |
| `JADAWEL_CADDY_DEFAULT_SERVERS_LISTENER` | Listener the shipped `servers` block applies to; empty means all. The all-in-one image sets it to `off` when `JADAWEL_CADDY_GLOBAL_CONF` has its own `servers {` block, because Caddy does not start with two. With the separate Caddy image, set it to `off` yourself in that case. | — |
| `JADAWEL_CADDY_TRUSTED_PROXIES` | Address ranges of the proxies in front of Caddy, separated by spaces, or `private_ranges`. Only they may say who the client is. Empty is right when clients connect to Caddy directly: what they claim about their address is then ignored. Behind another proxy or a hosting edge, empty makes all visitors share one address and so one rate limit. Never list ranges from which clients connect themselves, because they could then choose their own address. Caddy also passes on the `X-Forwarded-Proto` and `X-Forwarded-Host` of a trusted proxy. | — |
| `JADAWEL_CADDY_CLIENT_IP_HEADER` | Header of a trusted proxy that holds the client's address. In `X-Forwarded-For` the last address that is not a trusted proxy counts. Only choose another one if the proxy always overwrites it. | `X-Forwarded-For` |

Caddy tells the backend one address, the client's, however many proxies are in front of
it. Behind the shipped Caddyfile `JADAWEL_NUM_PROXIES` therefore stays `1`.

### General object cache

`JADAWEL_CACHE_TTL_SECONDS` bounds the Redis-backed cache of `Settings`, `User` and
database-token objects. It defaults to `120`, matching upstream 2.3, so a default
deployment answers repeated reads without a query. Mutation paths — saving settings,
changing a user or its profile, and rotating or deleting a token — invalidate the
entry through the receiving signals, so the next read repopulates it.

Set it to `0` to disable the cache entirely; the accessors short-circuit before
touching Redis, which is the behaviour every test run uses. Set a negative value only
to disable and make the intent explicit. If several backend processes share one Redis
the entries are invalidated for all of them; a local-memory cache backend would not
give that guarantee, which is why the invalidation paths are signal-driven rather than
in-process.

| Variable | Description | Default |
|---|---|---|
| `JADAWEL_CACHE_TTL_SECONDS` | Lifetime in seconds of cached `Settings`, `User` and database-token objects. `0` disables the cache. | `120` |

### Development profiling

`JADAWEL_ENABLE_SILK` defaults to `false`, including in the development
compose stack. Set it to `true` only while profiling an isolated request and
turn it off before functional, E2E, or concurrency testing. Silk records each
request and query in the application database and is not a production load
testing tool. `JADAWEL_DANGEROUS_SILKY_ANALYZE_QUERIES` remains a separate,
more dangerous opt-in and must never be enabled during functional testing.

The development compose stack publishes its media-only Caddy service on
`WEB_FRONTEND_PORT` (`4000` by default). Keep `MEDIA_URL` on that same port so
uploaded previews and downloads are exercised in local browser tests.

## Notes

- Anonymous visitors may still be served English if their browser sends
  `Accept-Language: en`, because Nuxt's `detectBrowserLanguage` writes an
  `i18n-language` cookie. Setting `NUXT_DEFAULT_LOCALE` alone does not override that.
- When adding a new backend setting backed by an env var, follow the
  `add-django-config-env-var` skill in `.agents/skills/` and add a row here.
