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
  applications, automations and their history, the trash. The API also lists snapshots;
  the interface has no screen for looking at those without changing them. Webhooks are
  closed, because the log of one keeps complete rows.
- Exporting a table, a view or the workspace, as for a member. An edit row link is left
  out of the file.
- Their own account: profile, notifications, leaving, a workspace of their own.
- Filtering and sorting on their own screen, which is saved nowhere. A saved filter on a
  field they can't see keeps counting, as it does for a table guest.
- Connecting an assistant that only gets the tools that read, and deleting their own
  assistants and API tokens.

## Ways to write that no operation guards

- **Edit row link** (the `form_view_edit_row` field). Whoever has the address can change
  the row, so the field is hidden from a Viewer everywhere, and a link they know anyway
  is refused while they are signed in. See the next section.
- **Forms.** A shared form works for a Viewer as for any visitor. One that isn't shared
  doesn't.
- **Imports** used to ask only for the right to export. They ask for the right to create
  applications as well.

## How the edit row link is kept away

1. Where a table is read for a Viewer, the field isn't there
   (`arabase/permissions/edit_row_links.py`): rows, views, history, exports, assistants
   and the events of an open table.
2. The link itself is taken out of everything else a signed-in Viewer is sent
   (`arabase/permissions/stored_edit_links.py`): every answer of the API, every realtime
   message and every result of an assistant's tool. This covers what was read as somebody
   else or was kept from before: data sources of pages and dashboards with their schema,
   the last test and the history of an automation, notifications, what Sanad answered, and
   a link that somebody pasted into a cell or a page.

The same two steps hold for a table guest for whom the link would do more than they may:
one who only reads, and an editor when the form asks for a field that is hidden from them
(docs/TABLE_LEVEL_ACCESS_PLAN.md).

A link is recognised by its signed token. Only links into a workspace where the person is
a Viewer or such a guest are taken out. A new endpoint needs nothing for this, but an address that serves
a file outside of the API does.

A visitor of a published page, a shared dashboard or a shared view who isn't signed in
gets what its author put there, a link included. So does a Viewer who opens it signed out.

## Things that act for a person

| What | When that person is a Viewer |
| ---- | ---- |
| Database token from before | Reads. Every write is refused |
| Assistant (address with a key, or sign-in) from before | Only the tools that read are listed and can be called |
| Sanad | The same, and it is told so |
| Approved page app | Reads. A page never has more rights than the person who looks at it |
| Fields they keep from their own assistant | Kept from that assistant. They don't close the field in the page apps of the workspace, as those of anybody else do. This also holds for what they protected before they became a Viewer: somebody else has to protect it as well |
| Automation step or data source whose integration was authorized by them | Reading steps go on, a writing step is refused. Somebody else has to authorize the integration again |
| Public form, published automation, public page or dashboard | Unchanged: nobody is signed in there |

## When the role changes while a page is open

The page loads the new permissions at once, so buttons come and go, and asks the person to
reload it. Until then it can still show what belongs to the old role, such as an edit row
link that was already on the screen. The server decides by the new role from the start.

A `Modal` or `Context` moves itself to the body. In a slot that Vue compares child by child
(`<client-only>`, a slot with `v-if`), it goes before every element with a `v-if`: an element
that comes back would be placed before its next sibling, which isn't there any more, and the
page ends in an error. `test/unit/arabase/movedToBody.spec.js` looks for this in all
templates.

## Not covered

- The address of an HTTP trigger can be read in the automation. Calling it runs the
  automation for anyone who has it, as before. It is part of what the step is, and a
  Viewer sees how an automation works.
- An edit row link that somebody pasted into a text cell is in the file when a Viewer
  exports the table or the workspace. The file is made and served outside of the API. The
  field itself is left out of a table export, and has no link in a workspace export.
- An email an automation or a form sends has what its author put in, also for a Viewer.
- A Viewer keeps what they saw or downloaded in an earlier role. A new link for the form
  (changing its address) ends all the links of its rows.
- A Viewer who also has an editor grant on a table is a Viewer, also for the edit link. The
  grant does nothing until the role changes.
- A table guest at the Viewer level is another role with its own rules
  (docs/TABLE_LEVEL_ACCESS_PLAN.md).
