# Release checklist: stages 2, 3 and 5

Browser sign-in for AI apps, undo of AI changes, interactive HTML pages, undo and
trash in the application builder, retry and wait in automations, dashboard filters
and an email queue that does not block other work. The general procedure is in
[DEPLOY_CRANL.md](DEPLOY_CRANL.md).

| | |
| --- | --- |
| Live now, and the rollback target | `ghcr.io/code92-dev/jadawel_cranl@sha256:e9b55fc5a56414e760fc0467b00d66beea5b97b312ea452fd7cbc4263cb77092` (`2.3.29`) |
| Commit to release | TO FILL IN |
| Tag | `2.4.0` |
| New image | TO FILL IN |

**It changes the database**, by adding only: core `0121` and `0122`, builder `0072`,
automation `0033` to `0035`, integrations `0033`, arabase `0025` to `0027`, and the
tables of `django-oauth-toolkit`. The old image runs on the changed database.

## Before

1. Every check of the pull request is green.
2. Take a database backup and confirm it finished.
3. Pick a quiet hour. Merging restarts production once. The migrations run before the
   site answers; one that has to wait for a busy table tries again for up to 10 minutes.
4. The published image can be pulled without a login (command in
   [RELEASE_STAGE_1.md](RELEASE_STAGE_1.md), with the new digest).

## Settings

- `NODE_OPTIONS=--max-old-space-size=512` is in the root `Dockerfile`. If CranL has its
  own `NODE_OPTIONS`, that one wins: set it to the same value or remove it.
- `JADAWEL_CADDY_TRUSTED_PROXIES=private_ranges`, then the check under "Rate limits per
  visitor" in [DEPLOY_CRANL.md](DEPLOY_CRANL.md). Sign-in works without it.

## Release

1. Merge the pull request into `main` by rebase. Its root `Dockerfile` pins the new
   image, so the merge deploys.
2. When CranL says `done`, use Actions → **Reload** if the old container still answers.

## Check on the live site

Everything in the list of [RELEASE_STAGE_1.md](RELEASE_STAGE_1.md), with memory under
1.9 GB of the 2 GB, and:

- The container log shows the migrations above as `OK`.
- `POST /mcp` answers 401 with a `WWW-Authenticate` header, and
  `/.well-known/oauth-protected-resource/mcp` names the public address as `resource`.
- A real AI app connects by signing in through the browser and lists tables. An existing
  `/mcp/…/sse` connection still works.
- A row changed by the AI shows under the recent changes, and undo brings the old value back.
- An HTML page asks for approval, shows and changes data after it, and stops asking for
  data when its HTML changes, until it is approved again.
- An older HTML page still looks and works as before.
- In the application builder: delete an element, undo, delete again, restore from trash.
- An automation with a wait step of one minute continues by itself.
- A dashboard with a filter: choosing a value changes the widgets, for a public visitor too.
- A password reset email arrives.

## Roll back

Do this if sign-in, tables, shared pages or live updates fail and a Reload does not help.

1. In the container that still runs the new image, run both commands under "Going back to
   an older image" in [DEPLOY_CRANL.md](DEPLOY_CRANL.md): `empty_builder_trash --yes`
   (permanent) and `end_waiting_runs --yes`.
2. Right after it, set `ARG JADAWEL_IMAGE` back to the digest of 2.3.29 above, commit,
   push to `main`, then Actions → **Reload**.
3. Repeat the checks of stage 1.

Leave the database and its migrations alone. Apps connected through the new sign-in stop
working until the new image is back; pages with an approval show without their data.
