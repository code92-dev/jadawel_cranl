# The workspace Viewer role

A Viewer sees what a member sees in the workspace and changes nothing. The server
decides this in `backend/src/arabase/permissions/viewer_role.py`; the interface asks
the same list and hides what it refuses.

## How it is decided

`VIEWER_ALLOWED_OPERATIONS` lists the reviewed operations a Viewer keeps. Everything
else is refused, so an operation that is added later stays closed until somebody has
looked at it. `VIEWER_DENIED_OPERATIONS` decides nothing: it records what was reviewed
and refused. `backend/tests/arabase/test_viewer_read_only.py` fails when an operation is
in neither list.

The workspace sends the allowlist to the interface
(`ViewerRolePermissionManagerType` in `web-frontend/modules/arabase/permissions.js`), so
`$hasPermission` gives the server's answer. It only knows the open workspace.
`isViewer(workspace)` in `modules/arabase/viewerRole.js` is for lists of all workspaces
and for settings that belong to one of them.

## What stays open

- Everything that reads: tables, rows and their history, views, dashboards, pages,
  applications, automations and their history, the trash. The API also lists snapshots
  and webhooks; the interface has no screen for looking at those without changing them.
- Exporting a table, a view or the workspace, as for a member. An edit row link is left
  out of the file.
- Their own account: profile, notifications, leaving, a workspace of their own.
- Filtering and sorting on their own screen, which is saved nowhere.
- Connecting an assistant that only gets the tools that read, and deleting their own
  assistants and API tokens.

## Ways to write that no operation guards

- **Edit row link** (the `form_view_edit_row` field). Whoever has the address can change
  the row, so the field is hidden from a Viewer everywhere, and a link they know anyway
  is refused while they are signed in.
- **Forms.** A shared form works for a Viewer as for any visitor. One that isn't shared
  doesn't.
- **Imports** used to ask only for the right to export. They ask for the right to create
  applications as well.

## Things that act for a person

| What | When that person is a Viewer |
| ---- | ---- |
| Database token from before | Reads. Every write is refused |
| Assistant (address with a key, or sign-in) from before | Only the tools that read are listed and can be called |
| Sanad | The same, and it is told so |
| Approved page app | Reads. A page never has more rights than the person who looks at it |
| Automation step or data source whose integration was authorized by them | Reading steps go on, a writing step is refused. Somebody else has to authorize the integration again |
| Public form, published automation, public page or dashboard | Unchanged: nobody is signed in there |

## Not covered

- An address that itself allows a change can still be read where an author wrote it down:
  an edit row link in a page, in a message or in the history of an automation, or the
  address of an HTTP trigger. It works for a signed-out visitor who has it, as before.
- A Viewer who also has an editor grant on a table is a Viewer. The grant does nothing
  until the role changes.
- A table guest at the Viewer level is another role with its own rules
  (docs/TABLE_LEVEL_ACCESS_PLAN.md).
