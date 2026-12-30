# Release checklist: stage 1

Releases the commits up to PR #65. No database migration and no new required
environment variable. The general procedure is in [DEPLOY_CRANL.md](DEPLOY_CRANL.md).

| | |
| --- | --- |
| Live now, and the rollback target | `ghcr.io/code92-dev/jadawel_cranl@sha256:3a4eb55aa6b832975465de7410d061a71f4756f508bb1f2f74a76f12965088be` (`2.3.28-media-cache`) |
| Commit to release | `6fa7b291` |
| Tag | `2.3.29`, built from this commit on the PR branch on 2026-12-30 |
| New image | `ghcr.io/code92-dev/jadawel_cranl@sha256:e9b55fc5a56414e760fc0467b00d66beea5b97b312ea452fd7cbc4263cb77092` |

## Before

1. Every check of PR #65 is green.
2. Take a database backup (Admin → Backup, or a snapshot in CranL) and confirm it finished.
3. Pick a quiet hour. Production restarts once, when the PR is merged: the pin of the
   new image is part of it.
4. The GHCR package must stay public, although the repository is private: CranL
   pulls without a login. This must print `200`:

   ```bash
   T=$(curl -s "https://ghcr.io/token?scope=repository:code92-dev/jadawel_cranl:pull&service=ghcr.io" | jq -r .token)
   curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $T" \
     -H 'Accept: application/vnd.oci.image.index.v1+json' \
     https://ghcr.io/v2/code92-dev/jadawel_cranl/manifests/sha256:e9b55fc5a56414e760fc0467b00d66beea5b97b312ea452fd7cbc4263cb77092
   ```

## Release

1. Merge PR #65 into `main` by rebase. The merge deploys, because the root
   `Dockerfile` in it already pins the new image.
2. When CranL says `done`, use Actions → **Reload**. A change of digest alone has
   left the old container running before.

## Check on the live site

- The container log has `Local template catalog is ready after migrations` and no
  `Traceback`, `FATAL` or repeated restarts.
- `https://app.jadawl.site/api/_health/` answers 200, and Admin → Health is all green.
- The new code is running: the `/_nuxt/` file names in the source of `/login`
  differ from before the release.
- Sign in with an email and password, and with two-factor sign-in.
- Open a large table, change a cell, and see it change in a second browser window.
- Upload an image. Open an older one, and its thumbnail.
- In a private window: a shared grid, a form (send one entry), a Page view, a
  shared dashboard and a published app on its own domain, including any embedded
  content in it.
- An automation runs after a new row. A CSV export downloads.
- Send yourself a password reset email.
- An AI client still connects with its existing `/mcp/…/sse` address and lists tables.
- `/api/arabase/mcp/protection/readiness/` answers `"ready":true`.
- Sanad answers one question.
- `/api/billing/admin/plans/` and `/api/organizations/admin/` ask for a sign-in
  when signed out, and their admin pages open for an administrator.
- Memory in CranL stays under about 3 GB of the 4 GB after half an hour.

## Roll back

Do this if sign-in, tables, shared pages or live updates fail and a Reload does not help.

1. Set the line in the root `Dockerfile` back to:

   ```dockerfile
   ARG JADAWEL_IMAGE=ghcr.io/code92-dev/jadawel_cranl@sha256:3a4eb55aa6b832975465de7410d061a71f4756f508bb1f2f74a76f12965088be
   ```

2. Commit (`chore(deploy): roll back to 2.3.28-media-cache`), push to `main`, then
   Actions → **Reload**.
3. Repeat the checks above.

Leave the database alone. The two versions use the same tables, so data written by
the new version stays readable. Restore the backup only if data itself is damaged:
that loses everything entered since.

## Rehearsal on 2026-12-30

The image was built from `18cf51a5` and run with the root `Dockerfile`, 4 GB of
memory, Postgres 16 and Redis 7, in this order on one database: live image, new
image, live image, new image. Each switch kept all data and passed every check.
`6fa7b291` came later and was not in it: it adds a test fix and one correction in
`signed_out_filters.py`, with no migration or setting.

| | Live image | New image |
| --- | --- | --- |
| Ready on an existing database | 15 s | 12–16 s |
| Memory after the checks | 1.55 GB | 1.50 GB |
| Highest memory, under 45 s of load for the new image | 1.7 GB | 2.6 GB |

These are times on a desktop computer; CranL is slower. The rehearsal had no S3,
email, HTTPS, second hostname for build files or AI provider, so those lines of the
live check matter most.

The published image `2.3.29` itself was then started on the same database: ready in
31 seconds on a busy computer, every check passed, 1.6 GB of memory at most.
