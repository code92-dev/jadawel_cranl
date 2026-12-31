# Release checklist: stages 2, 3 and 5

Browser sign-in for AI apps, undo of AI changes, interactive HTML pages, undo and
trash in the application builder, retry and wait in automations, dashboard filters
and an email queue that does not block other work. The general procedure is in
[DEPLOY_CRANL.md](DEPLOY_CRANL.md).

| | |
| --- | --- |
| Live now, and the rollback target | `ghcr.io/code92-dev/jadawel_cranl@sha256:e9b55fc5a56414e760fc0467b00d66beea5b97b312ea452fd7cbc4263cb77092` (`2.3.29`) |
| Commit to release | `73df2d1e` |
| Tag | `2.4.0` |
| New image | `ghcr.io/code92-dev/jadawel_cranl@sha256:58fd5fe4bd23ebf7acb1a1ae10d75acd5f80fed62c18bbd513c3208336a476c6` |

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

- `NODE_OPTIONS=--max-old-space-size=512` is set in CranL since 2026-12-31 and also in the
  root `Dockerfile`. Nothing to do.
- A restart in CranL starts the new container next to the old one for about a minute, so
  2.3.29 briefly runs on the changed database. The rehearsal below covers that.
- `JADAWEL_CADDY_TRUSTED_PROXIES=private_ranges` and `JADAWEL_CADDY_CLIENT_IP_HEADER=X-Real-IP`
  are set since 2026-12-31, see "Rate limits per visitor" in [DEPLOY_CRANL.md](DEPLOY_CRANL.md).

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

## Rehearsal on 2026-12-30 and 31

A complete image was built from the joined code and run with the root `Dockerfile`, 2 GB
of memory, Postgres 16 and Redis 7, on one database with sample data: 2.3.29, the new
image, 2.3.29, the new image. No rows were lost in
any switch. Later changes to the app: one Arabic label, and AI connections that recover
after a restart of the database. With the last one, the first start was rehearsed again
(21 of 21 checks), and then Postgres was restarted: 18 of 18 connections worked afterwards,
where the build before it failed all of them.

| | New image, first start | Back to 2.3.29 | New image again |
| --- | --- | --- | --- |
| Ready | 29 s, with the migrations | 12 s | 11 s |
| Checks | 21 of 21 | all, see below | 21 of 21 |
| Highest memory | 1.51 GB | 1.52 GB | 1.97 GB under load, nothing killed |

Before going back, a page and an element of the application builder were in the trash and
one automation run was waiting. Both commands removed exactly these, and the clean-up of
2.3.29 ran without an error. The workflow with the wait step failed on 2.3.29, as
[DEPLOY_CRANL.md](DEPLOY_CRANL.md) says; the other automations ran.

Not in the rehearsal: S3, email delivery, HTTPS, CranL's edge and its health check, and a
real AI app signing in. Those lines of the live check matter most.

The migration tests marked `once_per_day_in_ci` are not part of the automatic checks. They
need `JADAWEL_TESTS_SETUP_DB_FIXTURE=off`. Several tests of old upstream migrations fail,
on 2.3.29 as well: they migrate backwards past the rename to Jadawel.
