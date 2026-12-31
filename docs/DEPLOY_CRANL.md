# Deploying Jadawel to CranL

## Current production target (September 2026)

Production is `https://app.jadawl.site`, mapped in CranL to **jadawel-org**
(`8ff2d656-4fde-4513-adf3-6b9c20434867`, Saudi-5), whose default domain is
`jadawel-org-sudtap.cranl.net`. The older **jadawel** / `jadawel-img0kf.cranl.net`
app is not this production target. The root `jadawl.site` is the marketing site.
Deploy from `code92-dev/jadawel_cranl`, branch `main`.

Billing and Organizations are standalone plugins under `plugins/`. Their Python
packages must be installed in the backend production image, their Nuxt modules
compiled in the frontend image, and their backend discovery folders included in
the all-in-one-lite image. Committing the plugin sources alone does not install
them. The publish workflow checks their API routes and migrations before pushing.
Build them on GitHub; runtime frontend compilation exceeds the CranL memory budget.

After deploying the digest pin, use Actions → Reload and verify production health
plus `/api/billing/admin/plans/` and `/api/organizations/admin/`. Anonymous calls
to these administrator endpoints must require authentication, rather than return
`URL_NOT_FOUND`. Verify the admin pages with an authenticated administrator too.
Moyasar credentials and live-payment activation remain separate environment settings.

The older setup notes below describe the original deployment and retain historical
hostnames and repository ownership; use the current target above for releases.

## Which repository is this?

`Azizahmed/jadawel_cranl` — a deployment copy, originally branched from
`Azizahmed/Jadawel` at `codex/hostinger-coolify-deploy` and carrying the root
`Dockerfile` and `publish-image.yml` on top of it.

**This is now the only deployment.** The Coolify instance it was once kept
separate from, `jadawel.azoz.cloud`, has been switched off and will not be used
again; `codex/hostinger-coolify-deploy` is stale and nothing watches it.

Code changes belong in `Azizahmed/Jadawel`. To bring them here, fast-forward this
repository's `main` from the `origin` branch being released, then publish a new
image. Committing feature work directly here diverges the two trees with no path
back.

[DEPLOYMENT.md](DEPLOYMENT.md) describes the retired Coolify setup and applies to
nothing that runs. The differences that shape everything below:

- **No Docker Compose build pack.** The new-app wizard offers Railpack
  (auto-detect) and Dockerfile, nothing else. `docker-compose.yml` is unusable.
- **Railpack cannot build this repo.** It looks for an application manifest at
  the root; this is a monorepo whose manifests live in `backend/` and
  `web-frontend/`. Detection fails before any build step, with
  `Railpack could not determine how to build the app`.
- **Build type and branch are set only at creation.** The Settings tab exposes
  domain, port and delete; there is no update-application endpoint in the API.
  Changing either means creating a new app and deleting the old one.
- **The app runs with 2 GB of memory** (measured on 2026-12-30; earlier notes said
  4 GB). The Nuxt production build needs far more, so building this repo on CranL
  fails regardless of configuration. Without a limit on Node the app itself runs out
  too: with 20 simultaneous visitors on a local copy, 2.3.28 left 38 of 136 requests
  unanswered and 2.3.29 had processes killed. With `NODE_OPTIONS` below, 2.3.29
  answered all 538 and peaked at 1.8 GB.
- **CranL terminates TLS and routes to the container itself.** No Traefik
  labels, no external proxy network, no certresolver — all of which the Coolify
  compose file exists to configure.
- **No persistent volume.** Anything written inside the container is lost on
  redeploy.

## The shape of the deployment

Because the app cannot be built on CranL, the build moves to GitHub Actions
(16 GB runners) and CranL only pulls the result:

```
push to branch
  -> GitHub Actions (publish-image.yml): backend + web-frontend -> all-in-one-lite
       -> ghcr.io/azizahmed/jadawel_cranl:<tag>
            -> root Dockerfile: FROM that image
                 -> CranL builds a trivial one-line image and runs it on :80
                      -> managed Postgres + managed Redis + S3
```

The `prod-lite` variant is used deliberately. The full all-in-one image embeds
Postgres and Redis under `/jadawel/data`, which on a host with no persistent
volume means the database is destroyed on every redeploy.

**Every push to `main` redeploys production** (observed 2026-11-10: each of two
pushes produced its own CranL deployment). The redeploy rebuilds the root
`Dockerfile`, which pulls the pinned image, so application code changes only when
the pin does. Publish first, then push the pin; that push is the deploy. Any
other push to `main` restarts production on the same image. Environment changes
in the dashboard are not pushes and still need a manual Redeploy.

## 1. Publish an image

Actions → **Publish all-in-one image** → Run workflow, on `main`, with a tag such as `2.2.2`. Expect 30–60
minutes cold. It pushes `ghcr.io/azizahmed/jadawel_cranl:<tag>` and `:latest`.

Then decide the package's visibility, at
`github.com/users/Azizahmed/packages/container/jadawel_cranl/settings`:

- **Public** — CranL pulls with no credentials. The repository stays private,
  but the built application (including the fork's frontend bundle) becomes
  publicly downloadable.
- **Private** — requires CranL to hold a GHCR pull credential. If the wizard has
  no registry-credentials field, this option does not work and the image must be
  public.

Pin the published tag in the root `Dockerfile` (`ARG JADAWEL_IMAGE=...`) and
commit. Leaving it at `latest` means a redeploy silently picks up whatever was
published most recently.

## 2. Create the managed backing services

New → Database, twice: **Postgres** and **Redis**. Note each connection string.
Both are mandatory — `prod-lite` contains no database or cache of its own, and
the container filesystem does not survive a redeploy.

Uploaded files need S3 for the same reason; without `AWS_*` set they are written
to `/jadawel/data/media` and vanish on the next deploy.

## 3. Create the app

New app, and because these cannot be changed afterwards, get them right first
time:

| Setting | Value |
|---|---|
| Repository | `Azizahmed/jadawel_cranl` |
| Branch | `main` |
| Build Type | **Dockerfile** |
| Port | **80** — the image serves through its bundled Caddy, not 3000 |

The Dockerfile must be named `Dockerfile` and sit at the repository root, which
is where this repo now keeps it, regardless of what the wizard's path field
suggests.

## 4. Environment variables

```bash
for n in SECRET_KEY JADAWEL_JWT_SIGNING_KEY; do echo "$n=$(tr -dc 'a-z0-9' </dev/urandom | head -c50)"; done
```

The list below was written before the first deploy and proved incomplete. Five
more settings turned out to be mandatory. The internal frontend port must also
be pinned to 3000, which the root deployment `Dockerfile` now does because
CranL reserves the `PORT` environment key. See [cranl_fix.md](../cranl_fix.md)
for the full working set and why each is needed.

| Variable | Value | Why |
|---|---|---|
| `PORT` | **Do not add in CranL** | CranL injects and reserves `PORT=80`, and its dashboard now filters attempts to persist a replacement. The root deployment `Dockerfile` scopes `PORT=3000` to the Supervisor web-frontend program instead, leaving Caddy on `:80`. `NITRO_PORT` does not override CranL's injected value. |
| `POSTHOG_PROJECT_API_KEY`, `POSTHOG_HOST` | **Do not add in CranL** | PostHog is disabled for this deployment. The root `Dockerfile` forces both the legacy and Nuxt runtime names empty because CranL can retain deleted values in an existing container. |
| `DISABLE_VOLUME_CHECK` | `yes` | Boot otherwise stops at the unmounted-data-folder warning. Safe: Postgres and Redis are external. |
| `JADAWEL_RUN_MINIMAL` | `yes` | Folds the export worker into the main worker, to save memory. |
| `JADAWEL_AMOUNT_OF_WORKERS` | `1` | Required for the above to take effect. |
| `NITRO_CLUSTER_WORKERS` | `2` | Uses both bounded SSR workers validated by the production load gate. The root Dockerfile also sets this value; keep it explicit if the app is recreated from another deployment file. |
| `NODE_OPTIONS` | `--max-old-space-size=512` | Keeps each page server within the 2 GB of the app. The root Dockerfile also sets it from the release after 2.3.29. |
| `SYNC_TEMPLATES_ON_STARTUP` | `false` | Drops a step that can take 30 minutes from every boot. |
| `JADAWEL_TRIGGER_SYNC_TEMPLATES_AFTER_MIGRATION` | `false` | The fork reconciles its six authoritative local templates synchronously after migrations. Leave core's broad 150+ template sync disabled; `ArabaseConfig` also enforces this setting in-process. |
| `SECRET_KEY` | *generated* | Must be set explicitly. `jadawel.sh` otherwise generates one into `/jadawel/data/.secret`, which is ephemeral here — so every redeploy would invalidate all sessions. |
| `JADAWEL_JWT_SIGNING_KEY` | *generated* | Same, via `.jwt_signing_key`. Regenerating it logs everyone out. |
| `JADAWEL_PUBLIC_URL` | `https://jadawl.site` | Must exactly match the browser URL, scheme included, no trailing slash. |
| `NUXT_APP_CDN_URL` | `https://jadawel-org-sudtap.cranl.net` | Hostname the browser fetches `/_nuxt/*` and `/fonts/*` from. Must be a host of this same app that the browser never holds a cookie for, so CranL's edge caches the files (see Troubleshooting, 429/504 on `/_nuxt`). No trailing slash. Unset, assets load from the page's own host. |
| `DATABASE_URL` | *from managed Postgres* | Or the `DATABASE_HOST` / `PORT` / `NAME` / `USER` / `PASSWORD` set. |
| `REDIS_URL` | *from managed Redis* | Or the `REDIS_HOST` / `PORT` / `PASSWORD` set. |
| `JADAWEL_MCP_PROTECTION_REDIS_URL` | *leave unset* | Optional dedicated Redis vault. Unset, mask tokens live in the app's PostgreSQL and nothing else is needed. Never reuse `REDIS_URL`. |
| `JADAWEL_MCP_PROTECTION_FINGERPRINT_KEYS` | *optional JSON keyring* | Unset, a key is derived from `SECRET_KEY`. Set private base64-encoded 32-byte HMAC keys only to rotate independently; retain the previous key for 24 hours. |
| `JADAWEL_MCP_PROTECTION_ACTIVE_KEY_ID` | *with the keyring only* | Must name one entry in the fingerprint keyring. |
| `FEATURE_FLAGS` | *not needed for MCP* | Field protection is on by default. `mcp-protected-fields-staff` on its own restricts it to staff; an existing `mcp-protected-fields` value is harmless. |
| `DISABLE_EMBEDDED_PSQL` | `yes` | **Required on the lite image.** Without it the startup script runs `chown -R postgres:postgres` for a user that only exists in the full image, and a missing database silently becomes a confusing failure instead of a loud one. |
| `DISABLE_EMBEDDED_REDIS` | `yes` | Same, for `chown -R redis:redis`. |
| `AWS_ACCESS_KEY_ID` | | Uploads are lost on redeploy without S3. |
| `AWS_SECRET_ACCESS_KEY` | | |
| `AWS_STORAGE_BUCKET_NAME` | | |
| `AWS_S3_REGION_NAME` | | |
| `AWS_S3_ENDPOINT_URL` | | Only for non-AWS S3. |

Leave `JADAWEL_CADDY_ADDRESSES` unset. Its `:80` default is correct — CranL owns
TLS, and pointing Caddy at an `https://` address makes it try to obtain its own
certificate on a port it cannot reach, which hangs the deploy.

Optional SMTP (password resets and invitations do not work without it) — same
variables as [DEPLOYMENT.md §3](DEPLOYMENT.md).

## 5. Deploy and create the first account

Migrations run automatically on startup. Watch the log until the backend reports
it is listening, then open the domain and **sign up through the web form**. The
first account created becomes staff.

Do not use `createsuperuser` for it: the `show_admin_signup_page` flag is only
cleared by the signup API, so a CLI-made account leaves it set and `/login`
redirects to `/signup` permanently, with no way in through the UI.

## Updating

1. Push code to `main`. CranL redeploys at once, still on the old image.
2. Run the publish workflow to build a new image tag.
3. Bump `ARG JADAWEL_IMAGE` in the root `Dockerfile`, commit and push. CranL
   deploys this push by itself; no manual Redeploy is needed.
4. Verify the behaviour on production rather than trusting CranL's `done`.

Skipping step 2 or 3 redeploys the same image. Set any new environment variable
in CranL and press Redeploy once the image is live.

### Going back to an older image

Builder pages, elements, data sources, workflow actions and integrations go to the
trash since migration `builder.0072_builder_undo_and_trash`. An image from before
that doesn't know this trash:

- its clean-up stops at the first such entry on every run, so nothing at all is
  permanently deleted anymore, tables and rows included;
- it shows trashed pages and actions again, and the next publish includes them.

So empty that trash first, in the container that still runs the **new** image, and
bump `ARG JADAWEL_IMAGE` back right after. Anything trashed in between needs another
run.

```bash
cd /jadawel/backend/src/jadawel
/jadawel/venv/bin/python manage.py empty_builder_trash        # only shows the numbers
/jadawel/venv/bin/python manage.py empty_builder_trash --yes  # deletes
```

This is permanent: these items can't be restored afterwards, other than from a
[database backup](BACKUP_RESTORE.md). Leave that migration in place, the older
image runs with it. If an older image is already running, deploy the new one again,
run the command and go back once more.

**Automations that wait or retry.** An image from before the wait and retry steps
does not know their tasks. Runs that are waiting or about to retry would stay
"started" and count towards the limit of runs. Just before going back, while the
container still runs the new image:

```bash
cd /jadawel/backend/src/jadawel
/jadawel/venv/bin/python manage.py end_waiting_runs        # only shows what it would do
/jadawel/venv/bin/python manage.py end_waiting_runs --yes  # ends the runs
```

The command also lists every workflow with a step an older image may not know: "wait",
"go back to a step", "start another workflow", "add rows" and "update rows". Such an image
cannot open these workflows or their history, and it cannot delete such a step or anything
that has one. That stops more than the workflow itself:

- **The trash.** Its clean-up takes the oldest entry first and stops at an error. So once
  such a step in the trash is due, after three days, nothing in the trash of the whole
  site is permanently deleted anymore, tables and rows included. The same goes for a
  trashed workflow, automation or workspace that has one.
- **Earlier published versions.** Publishing the workflow again fails, and so does the
  hourly clean-up of old runs, for all workflows.

So do this, in this order, while the container still runs the new image:

1. Run `end_waiting_runs` without options and look at the list. Remove the step from
   the workflows in `editor`, and publish those with `published` again. Delete a
   `snapshot` that is listed.
2. Remove the steps nobody uses anymore, from the trash, earlier versions and test runs:

   ```bash
   /jadawel/venv/bin/python manage.py end_waiting_runs --remove-steps        # only shows the numbers
   /jadawel/venv/bin/python manage.py end_waiting_runs --remove-steps --yes  # ends the runs and removes the steps
   ```

3. The list at the end has to be empty. Then deploy the older image right away: runs that
   start waiting and steps that are trashed after the command are not covered.

The command never touches a workflow that is being edited, or its current published
version, also when that is paused or disabled. What it removes is gone for good, together
with the entries of that step in the history. A workflow in the trash can still be restored,
without the step, and has to be published again.
The tables and workflows these steps point to are no problem: the database clears the
reference itself when the older image deletes one. If the older image already knows some of
the steps, those are listed and removed too, although they could stay.

Leave the migrations in place: the older image works with the extra columns.

## MCP sign-in

AI apps connect to `<JADAWEL_PUBLIC_URL>/mcp` and sign the person in through the browser.
**Nothing needs configuring**; the routes are in the image's Caddyfile. After a deploy
that carries it, `curl -i -X POST https://<domain>/mcp` answers `401` with a
`WWW-Authenticate` header, and
`https://<domain>/.well-known/oauth-protected-resource/mcp` answers JSON whose `resource`
is the public address. A wrong `resource` means `JADAWEL_PUBLIC_URL` is wrong, and no app
can connect. Details: `docs/MCP_SIGN_IN.md`.

### Rate limits per visitor

Signing in works without this, but until it is done **all visitors share one limit** for
starting a sign-in and registering an app: someone who sends 30 bad requests a minute
keeps others from starting one. Apps that are already connected are not affected. The
same goes for the contact form and the password of shared dashboards.

The reason is that Caddy in the container is reached through CranL's edge and does not
trust anybody to say who the visitor is. How that edge reaches the container is not
documented by CranL.

**Set and checked on 2026-12-31:** `JADAWEL_CADDY_TRUSTED_PROXIES=private_ranges` and
`JADAWEL_CADDY_CLIENT_IP_HEADER=X-Real-IP`. With the first alone the site saw the changing
addresses of CranL's CDN. With both, one network was limited after 30 requests while
another was not, and made-up `X-Forwarded-For`, `X-Real-IP` and `True-Client-IP` headers
changed nothing. Repeat this check when CranL changes its edge:

1. In CranL set `JADAWEL_CADDY_TRUSTED_PROXIES=private_ranges` and leave
   `JADAWEL_NUM_PROXIES` unset or `1`. Press Redeploy.
2. From one network, use the limit up. The last answers must be `429`:

   ```
   for i in $(seq 35); do curl -s -o /dev/null -w '%{http_code} ' \
     'https://<domain>/oauth/authorize/?client_id=check'; done
   ```

3. Within the same minute, send one such request from another network (a phone without
   Wi-Fi). It must **not** be `429`. Repeat both a few times, because an edge has several
   servers.
4. While the first network still gets `429`, send the request from there with
   `-H "X-Forwarded-For: 203.0.113.7"`, and with `-H "X-Real-IP: 203.0.113.7"`. It must
   **stay** `429`. If not, visitors can choose their own address: empty the setting again.

If step 3 fails, one of these is the cause. CranL support can say which:

- The proxy in front of the container has a public address. Use its ranges instead of
  `private_ranges`.
- The last address in `X-Forwarded-For` is a server of the CDN, not the visitor. Either
  add the CDN's published ranges after `private_ranges`, or set
  `JADAWEL_CADDY_CLIENT_IP_HEADER` to the header in which the CDN puts the visitor's
  address, if it overwrites what a visitor sends.
- The proxy in front of the container replaces `X-Forwarded-For`. Then only such a header
  helps.

Ask CranL as well whether the app can be reached without passing the CDN, for example at
the ingress address or from other customers' containers. With a header of the CDN,
whoever can do that can choose their own address.

## MCP protected fields: the mask-token vault

An MCP endpoint can protect fields (national ID, phone, email). A row read that
touches one of them — the table holding it, or a table whose link, lookup or
formula fields derive from it — swaps each protected cell for a mask token, and
the vault remembers which cell each token stands for. With no working vault those
reads fail closed with `PROTECTION_UNAVAILABLE` while listing databases, tables
and schemas keeps working. That is the failure production hit in September 2026,
when the vault was Redis-only and had never been provisioned.

**Nothing needs configuring.** By default (`JADAWEL_MCP_PROTECTION_VAULT=auto`
with no Redis URL) the vault is the `MCPMaskTokenRecord` table in the app's own
PostgreSQL, shared by every worker and replica, and the fingerprint key is
derived from `SECRET_KEY` with a fixed salt. The table holds token digests,
bindings and keyed fingerprints — never a token, a value or a field name — and
the key is never written to the database, so a backup of it cannot be brute-forced
back to phone numbers or IDs. Rotating `SECRET_KEY` revokes every outstanding
token, which is safe: callers simply read again. Expired records are purged hourly
by Celery beat and in passing on issuance.

Optional hardening, only if you want it:

- **Independent key rotation** — set `JADAWEL_MCP_PROTECTION_FINGERPRINT_KEYS`
  (`{"k2026-09":"<base64 32 bytes>"}`, generated with
  `python3 -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"`)
  and `JADAWEL_MCP_PROTECTION_ACTIVE_KEY_ID`. Setting a keyring retires the
  derived key. To rotate, add the new key beside the old, switch the active ID,
  and remove the old key after 24 hours.
- **A dedicated Redis vault** — set `JADAWEL_MCP_PROTECTION_REDIS_URL` to a Redis
  with a bounded `maxmemory`, `maxmemory-policy noeviction`, and `CONFIG GET`
  allowed (many managed offerings disable it). Never reuse `REDIS_URL`.

**Verify** after a deploy:

- `GET /api/arabase/mcp/protection/readiness/` returns `{"ready":true,"reason":""}`
  (HTTP 200; 503 while not ready).
- `manage.py mcp_protection_check --strict` in the container passes.
- An MCP `list_table_rows` on a protected table returns rows whose protected
  cells are `{"$jadawelProtected": {...}}` and whose other cells are plain.

Readiness reasons: `PROTECTION_VAULT_UNAVAILABLE` (database vault unreachable or
full), `PROTECTION_REDIS_UNAVAILABLE` (Redis selected but unreachable, unbounded,
not `noeviction`, `CONFIG` refused, or at 60 % of its memory limit) and
`PROTECTION_KEY_UNAVAILABLE` (a configured keyring does not contain a base64
32-byte key for the active ID). Creating or extending a protection policy is
refused while readiness fails; removing protection is always allowed.

## MCP protection load canary

For the optional dedicated Redis vault only: after provisioning it, run the
release canary from
an application container that can resolve its private Redis hostname:

```bash
docker exec jadawel_cranl-backend-1 sh -lc \
  'cd /jadawel/backend/src/jadawel && /jadawel/venv/bin/python manage.py mcp_protection_load --yes'
```

The command uses synthetic values, creates and removes its digest-only test
reservations, and prints only aggregate counts, memory, latency, and admission
results. It proves the 50,000-token global boundary, five-endpoint distribution,
cross-worker redemption, six-issuer/250 ms contention gate, and recovery after a
worker dies while holding an issuer lease against the actual Redis configuration.
Run it only against the isolated protection vault;
it deliberately removes keys under the MCP protection namespace during cleanup.

The Redis-interruption mutation rollback and production observability canaries
still require an operational drill with the deployment's normal database and
logging capture. Do not interrupt the live service to manufacture that evidence.

## Troubleshooting

**MCP lists tables and schemas but every row read returns
`PROTECTION_UNAVAILABLE`** — the endpoint protects fields and the mask-token
vault is not ready. Check `/api/arabase/mcp/protection/readiness/` and follow
[MCP protected fields](#mcp-protected-fields-the-mask-token-vault). Search
(`list_table_rows` with `search`) on a protected table fails closed by design.

**`Railpack could not determine how to build the app`** — the app was created
with the Railpack build type. It cannot be changed; recreate the app with
Dockerfile.

**Build OOMs or is killed with no error** — something is building the repo from
source rather than pulling the published image. Check that the root `Dockerfile`
is the one being used and that `ARG JADAWEL_IMAGE` points at a tag that exists.

**`denied` / `unauthorized` pulling from ghcr.io** — the GHCR package is private
and CranL has no credential for it. See §1.

**Container starts, then exits during startup with a `chown` error** —
`DISABLE_EMBEDDED_PSQL` / `DISABLE_EMBEDDED_REDIS` are not set. See §4.

**Everyone is logged out after each deploy** — `SECRET_KEY` or
`JADAWEL_JWT_SIGNING_KEY` is unset and being regenerated. See §4.

**UI loads but the grid stays empty and websockets fail** —
`JADAWEL_PUBLIC_URL` does not exactly match the browser URL.

**The template picker is empty or shows the upstream catalog** — startup did not
finish the fork's local catalog reconciliation. Read the migration/container log;
a successful startup records `Local template catalog is ready after migrations`
and exposes exactly six templates in two categories. Do not enable the broad core
template sync.

**`/api/*` returns a Nuxt 404 page instead of JSON** — the host being requested
is not named in `JADAWEL_PUBLIC_URL`, so `Caddyfile:82-131` routes backend paths
to the frontend. Add the extra host to `JADAWEL_EXTRA_PUBLIC_URLS`.

**Saving an MCP protection policy shows a network error or a CORS failure** —
confirm the running image allows `Idempotency-Key` in
`Access-Control-Allow-Headers`. Images up to 2.3.9 also need
`FEATURE_FLAGS=mcp-protected-fields`; later images enable protection by default.
A CranL environment save alone does not recreate the running container.

**Uploaded files disappear after a deploy** — no S3 configured. See §4.

**`/_nuxt/*` files fail with 429 or 504 and the page never finishes loading** —
the browser is fetching build assets from the app's own host. The app sets an
`i18n-language` cookie there, and CranL's edge never caches a request that
carries a cookie (`x-ggp-cache: BYPASS`), so every one of the ~150 chunks of a
page load reaches the container and the edge refuses or times out the burst.
Neither CranL's per-visitor rate limit nor a custom Allow rule changes this.
Set `NUXT_APP_CDN_URL` (§4) to a cookie-less host of the same app; the page then
references `<cdn>/_nuxt/…`, the edge answers those from its cache, and the
bundled Caddy serves the misses from disk with `Access-Control-Allow-Origin: *`.
Check from a shell:

```bash
curl -s https://app.jadawl.site/login | grep -o 'cdnURL:"[^"]*"'
curl -sD- -o/dev/null https://jadawel-org-sudtap.cranl.net/_nuxt/<file>.js | grep -i 'x-ggp-cache\|access-control'
```

The second answers `MISS` once and `HIT` after. After a release, every chunk
is a `MISS` for the first visitor; warming the cache (fetch each `/_nuxt` file
named in the page once with `Accept-Encoding: gzip`) spares them that.

**A hard refresh (Ctrl+F5) logs CORS errors and `429 (Too Many Requests)` for
`/_nuxt` files** — the edge refuses one address once roughly 100–130 requests
arrive together, even for files it has cached, and its bare 429 carries no
`Access-Control-Allow-Origin`, so Chrome reports it as a CORS failure. A hard
refresh skips the browser cache and requests every file at once. From
2.3.26 the build emits no `<link rel="prefetch">` hints (53 per page before),
which keeps a page near 90–115 requests. Every CranL deploy, a docs-only push
to `main` included, empties the edge cache, so warm it again after each one.
