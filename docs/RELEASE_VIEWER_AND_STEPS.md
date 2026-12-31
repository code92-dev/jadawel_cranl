# Release checklist: read-only Viewers and three automation steps

The Viewer role can no longer change anything ([VIEWER_ROLE.md](VIEWER_ROLE.md)), and
automations can go back to a step, start another workflow and add or update many rows
([AUTOMATION_REDESIGN.md](AUTOMATION_REDESIGN.md)). The general procedure is in
[DEPLOY_CRANL.md](DEPLOY_CRANL.md).

| | |
| --- | --- |
| Live before, and the rollback target | `ghcr.io/code92-dev/jadawel_cranl@sha256:58fd5fe4bd23ebf7acb1a1ae10d75acd5f80fed62c18bbd513c3208336a476c6` (`2.4.0`) |
| Commit to release | `929433a5` |
| Tag | `2.5.0` |
| New image | `ghcr.io/code92-dev/jadawel_cranl@sha256:9613b258198e871119c0ef95cd7c52db1fdbc3d32f7244ad42b3e97606e64607` |

**It changes the database**, by adding only: automation `0036` to `0039` and integrations
`0034` to `0036`. 2.4.0 runs on the changed database.

## What people notice

- A Viewer sees everything and changes nothing. Before, that role could edit.
- An automation step on a table stops when the account that set it up was deactivated or
  became a Viewer.
- Edit row links are hidden from Viewers and from guests who may only read the table.
- Giving a guest a role asks for confirmation first.

## Before

1. Every check of the pull request is green, and a database backup finished.
2. Count on the live database, read-only: Viewers, integrations of a deactivated user or a
   Viewer, and edit row link fields. If one is not zero, tell the owner whom it concerns
   before releasing.
3. The published image can be pulled without a login.

No setting has to change. Three limits can be set, see "Limits of the automation steps"
in [CONFIGURATION.md](CONFIGURATION.md).

## Check on the live site

Everything in the list of [RELEASE_STAGES_2_5.md](RELEASE_STAGES_2_5.md) that needs no
account, the row counts from before, and:

- The three migrations of integrations and four of automation are applied.
- A Viewer opens a table, can't change a cell, and sees no edit buttons.
- An owner changes the role of a member in the workspace settings.
- A workflow with "add many rows" runs.

## Roll back

1. In the container that still runs the new image, follow "Going back to an older image"
   in [DEPLOY_CRANL.md](DEPLOY_CRANL.md) in the given order. Step 1 there matters: a
   workflow that still has a new step can't be opened or published by 2.4.0.
2. Set `ARG JADAWEL_IMAGE` back to the digest of 2.4.0 above, commit, push to `main`, then
   Actions → **Reload** if the old container still answers.

Leave the database and its migrations alone. On 2.4.0 a Viewer can edit again.

## Rehearsal on 2026-12-31

A complete image was run with the root `Dockerfile`, 2 GB of memory, Postgres 16 and Redis
7, on one database with sample data: 2.4.0, the new image, back to 2.4.0 as described
above, the new image again. All checks passed in every step, no rows changed in a switch,
every workflow could be published on both versions, and 1.6 GB was the highest memory.
