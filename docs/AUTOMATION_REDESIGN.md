# Automation redesign — recipes, step gallery, readiness (2026-09-28)

The automation editor ("أتمتة") worked but asked a lot of its user: an empty
workflow showed "Choose an event…" and five service names; every step was the
same grey card with a small icon (a bare "+" for "rows are created"); adding a
step meant reading a flat list of seventeen service names; nothing said which
steps were still unfinished except a yellow "Configure" on each; the settings
panel did not say which step it was editing; and "Last published" was
near-white on the light header. The Arabic had literal slips — the periodic
trigger read "الزناد الدوري", a gun's trigger.

This redesign gives automations the design of the redesigned dashboards and
applications (`docs/DASHBOARD_REDESIGN.md`, `docs/APPLICATION_REDESIGN.md`),
built the same way — fork stylesheets and components, a few logged core
patches — and goes further on ease: a workflow can be built whole from a
recipe, every step speaks plainly, and the editor always says what is left to
do.

## The step catalogue

`modules/arabase/automation/stepCatalog.js` places every step type in a
category that says what it is for, with one colour per job and an icon that
shows it. The locales give each a plain-language name and a line on when to
use it; the service's own name stays the default label on the canvas.

| Category              | Colour  | Steps (plain name)                                                                |
| --------------------- | ------- | --------------------------------------------------------------------------------- |
| Table events (starts) | sage    | When a row is added · When a row changes · When a row is deleted                  |
| Schedule (starts)     | amber   | On a schedule                                                                     |
| Web (starts)          | cyan    | When a web request arrives                                                        |
| Records               | sage    | Add a row · Update a row · Add many rows · Update many rows · Find a row · Find rows · Summarise rows · Delete a row |
| Messages              | blue    | Send an email · Post to Slack (Slack's logo)                                      |
| Logic                 | purple  | Split into branches · Repeat for each item · Go back to a step · Start another workflow · Wait |
| AI                    | magenta | Ask AI                                                                            |
| Web                   | cyan    | Call a web address                                                                |

Colour is never the only signal: every chip carries its icon and every place
that shows one also names the step. A step type added upstream later still
appears, in a fallback category with its own icon and name.

## Starting a workflow

An empty workflow opens on a **start screen** over the canvas:

**Recipes** — whole workflows for the jobs people automate most, built in one
click: the trigger and every step, in order, each named for what it does
("Every morning" → "Find the rows" → "Email the digest"). What is left is
choosing the tables and writing the message, which the canvas marks. Each card
draws its flow as step chips, a loop's steps framed inside it. They are grouped
by purpose:

| Group                | Recipe                          | Steps                                                      |
| -------------------- | ------------------------------- | ---------------------------------------------------------- |
| Tell people          | Email me when a row is added    | row added → send an email                                  |
|                      | Post new rows to Slack          | row added → post to Slack                                  |
|                      | Email when a row changes        | row changed → send an email                                |
|                      | Email the person in charge      | row added → find a row (the linked person) → send an email |
|                      | Follow up after a while         | row added → wait → find a row (read again) → send an email |
|                      | Remind until it is done         | row added → wait → send an email → find a row → go back    |
| Keep tables in order | Create a follow-up task         | row added → add a row                                      |
|                      | Archive finished rows           | row changed → add a row (archive) → delete a row           |
|                      | Keep a log of deleted rows      | row deleted → add a row                                    |
| On a schedule        | Daily digest                    | daily 08:00 → find rows → send an email                    |
|                      | Remind about overdue rows       | daily 08:00 → find rows → for each row: send an email      |
|                      | Weekly totals                   | Sunday 08:00 → summarise rows → send an email              |
|                      | Weekly summary in Slack         | Sunday 08:00 → summarise rows → post to Slack              |
|                      | Let AI sort your rows           | daily 08:00 → find rows → ask AI → update many rows         |
| Connect and decide   | Save web requests as rows       | web request → add a row                                    |
|                      | Save a list from a web request  | web request → add many rows                                |
|                      | Send new rows to another system | row added → call a web address                             |
|                      | Different steps for each status | row changed → split into branches                          |
|                      | Share steps between workflows   | row added → start another workflow                         |
|                      | Let AI fill in new rows         | row added → ask AI → update a row                          |

**Every event and every step is used by at least one recipe**, so each can be
met in a working flow. Two tests keep it so: `recipes.spec.js` checks the
registered step types against the recipes, and
`test_automation_step_catalog.py` checks the backend's node types against the
editor's catalogue and recipes — a type added later fails both until it is
described and has a recipe.

The scheduled recipes also set their schedule — daily at 08:00, or weekly on
Sunday (the start of the Saudi working week) at 08:00 — in the local time of
whoever builds them; the periodic trigger stores UTC, so the hour is converted
as its own form does.

A recipe is only offered when all its step types are installed. It is built
with the editor's own store actions, one step after another — a loop's steps
inside it, the next step after the loop — then named; a failure stops where it
is and leaves what was built, like steps added by hand. The trigger is selected
at the end, so its settings open first.

**Events** — every trigger as a card, grouped as Table events, Schedule and
Web, with its plain name and when it fires.

## The canvas

- **Step cards.** An icon chip in the step's category colour, the step's
  number on its corner (in reading order: a container's steps before what
  follows it, a router's branches in turn), the label and under it the step's
  plain name and category ("Add a row · Records"). A step that still needs
  setting up has an amber edge and a "Needs setup" pill whose tooltip gives the
  reason, taken from the step's own validation. The selected step has an accent
  outline and halo.
- **The readiness bar**, floating at the bottom of the canvas: a ring that
  fills as steps are set up, "2 of 4 steps set up" (or "All 4 steps are set
  up"), the workflow as a row of step chips — a dot marks each unfinished one,
  and any chip opens its step — and **Set up next**, which opens the first
  unfinished step.
- **Branch labels and connectors** in the page's quiet greys.

## Adding and replacing steps

The "+" between steps and "Replace" both open the **step gallery**: a search
field, a chip per category that jumps to it (so Messages — email and Slack —
is one click away however long the list), and the steps grouped by category,
each with its chip, plain name and one line. Search matches the plain name, the service name and both
descriptions; Enter picks the first match.

## The step panel

The settings panel opens with a header: the step's chip, "Step 2 of 4 ·
Records" (or "Starts the workflow · Table events"), its plain name and what it
does, and a status — "Set up" or the reason it is not.

## Fixes on the way

- "Last published" is readable (it was near-white on the light header).
- "Automation workflow not found." is translated.
- Arabic: "الزناد الدوري" → "جدول زمني"; "حدث الاختبار" (the test's event) →
  "اختبار الحدث"; "بدء تشغيل الاختبار" → "بدء تشغيل تجريبي"; "أثار في" →
  "وقت التشغيل".

## Where the code is

| Piece                                                   | Path                                                                                                  |
| ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| Catalogue, reading order, readiness                     | `web-frontend/modules/arabase/automation/stepCatalog.js`                                              |
| Recipes and their builder                               | `web-frontend/modules/arabase/automation/recipes.js`                                                  |
| Start screen, step gallery, readiness bar, panel header | `web-frontend/modules/arabase/automation/components/`                                                 |
| Styles                                                  | `web-frontend/modules/arabase/assets/scss/automation_canvas.scss`                                     |
| Core components patched                                 | see `PATCHES.md`, "Automation redesign"                                                               |
| Tests                                                   | `web-frontend/test/unit/arabase/automation/`; `backend/tests/arabase/test_automation_step_catalog.py` |

## Not done

- **Recipes that pick the table once** for the trigger and every step that
  uses it. Recipes set step types, names and schedules; tables, recipients and
  messages are chosen in each step.
- **Plain-language summary of settings** on the cards ("in Tasks, when Status
  changes"): each service type would need a describer.
- **Run history on the canvas** (last run's outcome per step).

## Steps ported from Baserow 3 (2026-12-30)

### Trying a step again

A step that calls something outside of Jadawel, or that works with rows, has an "If this
step fails" section: stop the run (the default), or try again up to 5 times. The waits are
2, 5, 15, 30 and 60 seconds. They don't hold a worker.

- Only failures that can pass are retried: a server that doesn't answer, is unknown or
  refuses the connection, a rate limit, an AI provider that is down. A missing field, a
  wrong password or key, or an unusable answer of the AI fails at once.
- A retry that the broker lost is made within about 6 minutes by the task that also picks
  up late waits.
- "Also try again when" is a formula on the result of the step, for example an HTTP
  answer of 500. An HTTP request with such an answer is a success otherwise.
- Only the failed step runs again. What it changed in the database is undone first,
  unless its own result was the reason to try again.
- The history shows each try with its error. Testing a single step never retries.
- The history loads the steps of a run when it is opened, 100 at a time with a note of how
  many there are, and the result of a step when that is opened. A browser that still has the
  page of the version before gets the first 100 steps of each run, and results up to 1 MB
  (compressed) together.

Splitting into branches, repeating for each item, waiting and answering a web request
don't have this section: they would fail in the same way again.

### Wait

"Wait" pauses the run for a number of seconds, at most 6 hours
(`JADAWEL_AUTOMATION_WAIT_MAX_SECONDS`), then goes on. The time can come from a field.

- A waiting run takes no worker. It is stored in the database, so it survives a restart, a
  deploy and an emptied Redis: a task that runs every minute picks up the runs that are
  late, also in the middle of a loop.
- The run goes on with the version of the workflow it started with. When the workflow was
  paused, disabled or deleted meanwhile, the run is stopped and its history says why.
  Baserow lets such a run go on.
- Stopping a waiting run works at once, also when an item of a loop already failed and a
  later one is waiting.
- A run may take 24 hours in all (`JADAWEL_AUTOMATION_WORKFLOW_TIMEOUT_HOURS`). A wait
  that would end later fails when it starts, and the next items of a loop don't start.
- Testing the single step doesn't wait. Testing the whole workflow does.

### Go back to a step

"Go back to a step" repeats the workflow from an earlier step, always or only while a
condition is met.

- It only goes back, to a step it always comes after, in the same loop. Going forward would
  skip steps whose result a later step needs. The trigger can't be chosen. Moving steps
  around doesn't clear the choice: the step then shows that it needs setting up, and a run
  fails there with a message.
- A run goes back at most 200 times (`JADAWEL_AUTOMATION_MAX_JUMPS_PER_RUN`), all its steps
  and all the items of its loops together. Then the run is stopped with an error, and the
  next items of a loop don't start. The time limit of a run counts as well.
- The next step reads the last result of a step that ran more than once. The history lists
  every time a step ran.
- A step that is replaced stays chosen. A step that was deleted doesn't: the run fails with
  a message, until it is restored or another step is chosen.
- Testing a later step goes straight to it. Testing the whole workflow goes back.

### Start another workflow

"Start another workflow" starts the published version of another workflow of the same
workspace, and goes on without waiting for it.

- Only a workflow that starts on a schedule or with a web request can be started. The
  second kind receives the data the step passes on as the body of the request. The other
  events have data only they can give.
- Whoever chooses the workflow needs the permission to change it, the same as for testing
  it. Later runs only check that it is still in the same workspace, not in the trash and
  published. The history says so when it isn't.
- **Chain limit.** Runs can start each other in a chain of at most 30
  (`JADAWEL_AUTOMATION_MAX_CHAIN_LENGTH`), a run started by a person, a schedule or a web
  request included. Then the next run isn't started and the history says why. This also
  counts for a workflow that starts because a step of another one, or of itself, added,
  changed or deleted a row. Before, only the number of runs per hour stopped such a circle.
  A step that calls the web address of a workflow starts a new chain. These refusals don't
  count as errors or runs of the workflow, so they can't disable it, and at most one every
  few seconds is added to its history.
- The other workflow keeps its own limit of runs. When it ran too often, the step fails and
  can be tried again. When it had too many errors, it is disabled as usual, with an entry in
  its own history and a notification. There is no retry condition for a step that
  succeeded, because that would start the workflow twice.
- A copy of both workflows starts the copy. A copy of one of them keeps starting the same
  workflow. An export that is imported without the other workflow has to be set up again.
- Testing this step really starts the other workflow.

### Add and update many rows

"Add many rows" and "Update many rows" save a list of rows of one table at once. The list
comes from one formula: a list of an earlier step, or a text with JSON such as
`[{"id": 1, "Name": "Sara"}]`, which is what an AI or another system answers with.

- A key is the name of a field. `field_12` and `12` work too, but a name keeps working in
  a copy in another workspace. "Update many rows" needs the `id` of every row.
- Rows that were read by "Find rows" can be used as they are: fields that can't be changed,
  such as a formula, are skipped.
- **At most 200 rows** (`JADAWEL_AUTOMATION_MAX_ROWS_PER_STEP`), which take about 2 seconds
  on a developer's computer. Files aren't fetched from a web address, because hundreds of
  downloads would hold the worker.
- **All rows are saved, or none.** The history says what is wrong with which rows, up to
  five of them, and that nothing was saved.
- A retry can't add rows twice: an attempt that failed left nothing behind, and there is no
  retry condition for one that succeeded.
- The step has the rights of the user of the integration, and no more. A field that is
  hidden from a guest is reported like one that doesn't exist, and is left out of the
  result.
- A workflow that starts when a row is added or changed, and saves rows in the same table,
  stops at the chain limit above.

### The account a step works with

- The steps that read or change a table have the rights of the user of their integration.
  When that account is deactivated, they fail and the history says so. Choose an integration
  of another user in these steps, and publish the workflow again. This is new for the steps
  that existed before, and only counts for workflows, not for applications and dashboards.
- When that user has become a guest, the steps don't return the fields hidden from guests,
  and the rows that start a workflow don't have them either.
