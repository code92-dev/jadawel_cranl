"""What an AI needs to know before it writes a page.

Returned as tool *output* rather than put in a tool docstring on purpose:
``MCPTool.list`` collapses a docstring with ``" ".join(description.split())``,
which would flatten every code block and list below into one unreadable line.
Handing it back from ``get_page_view`` keeps it intact.
"""

RUNTIME_CONTRACT = """\
# Writing a Jadawel page

A page is one self-contained HTML document. Write a complete document
(`<!doctype html>` … `</html>`); Jadawel injects its security policy and the
`jadawel` runtime into your `<head>` before rendering.

## The design is yours

Build whatever the user asked for, and make it good. There is no house template
to fill in, no component library to match, and no restriction on layout,
typography, colour or motion — a dense operations dashboard, a printable report,
a single headline number, a timeline, a poster. Judge it the way you would judge
a page you had designed from scratch for that person.

The rules below are not design rules. They describe a sealed room the page runs
in, and everything in it exists so that untrusted code can be shown real data
safely. Work within them and the visual result is entirely your call.

## Where your code runs

The document is rendered in an iframe with `sandbox="allow-scripts"` and
**without** `allow-same-origin`. Consequences you must design around:

- **No network access at all.** `fetch`, `XMLHttpRequest`, `WebSocket`,
  `EventSource` and `navigator.sendBeacon` are blocked by
  `connect-src 'none'`. Do not try to call the Jadawel API — the data you need
  is already handed to you.
- **No storage.** `localStorage`, `sessionStorage`, cookies and `indexedDB` are
  unavailable in an opaque origin. Hold state in JavaScript variables.
- **No external assets by default.** No CDN scripts, stylesheets, fonts or
  remote images. Write your own CSS and JS inline, and use inline SVG or
  `data:` URIs for graphics. If the view has `allow_external_resources` turned
  on, a small allowlist of CDNs becomes available — but ask before relying on
  it, because it is off by default.
- **No navigation.** `window.open`, top-level navigation and form submission
  are blocked. Links to other pages will not work.

None of this is a limitation to work around. It is what makes it safe to run
your code in front of somebody's real data.

## The data

Your script gets the view's rows through `window.jadawel`:

```js
window.jadawel.onData(({ fields, rows, view }) => {
  // fields: [{ id, name, type, order }]
  // rows:   [{ id, order, values: {...}, raw: {...} }]
  // view:   { id, name, count, rowLimit, truncated, locale, dir }
  render(rows)
})
```

`onData` fires as soon as the data is there and again on every refresh, so put
all your rendering inside it rather than reading `window.jadawel.rows` once at
load — on a slow connection that array is still empty.

- `row.values` is keyed by **field name**, e.g. `row.values['Customer']`.
- `row.raw` is keyed by `field_<id>` if two fields share a name.
- Values follow the field type: text/number/date are primitives (numbers arrive
  as strings to preserve decimals, dates as ISO strings), `single_select` is
  `{id, value, color}` or `null`, `multiple_select` and `link_row` are arrays,
  `file` is an array of `{url, visible_name, thumbnails}`, `boolean` is a bool.
  A field with no value is `null` — guard for it.
- `view.truncated` is `true` when the table has more rows than `view.rowLimit`.
  If it is, say so in the page rather than silently showing a partial total.

## Two things that are not taste

Everything about how the page looks is yours to decide. These two are not
aesthetic choices, and getting them wrong makes a good design read badly:

- **Direction.** Read `view.dir` (`'rtl'` or `'ltr'`) and set it on `<html>`.
  Jadawel is Arabic-first, so RTL is the common case. Build with CSS logical
  properties (`margin-inline-start`, `inset-inline-end`, `text-align: start`)
  rather than left/right, and the same design works in both directions instead
  of coming apart in one of them. Keep numbers in Western digits (0–9), in
  Arabic too — that is the house convention.
- **Honesty about the data.** If `view.truncated` is true, the page is showing
  part of the table; say so rather than presenting a partial figure as the
  total.

One practical note: the frame sizes itself to your content, so build for a width
and let the height follow (or call `window.jadawel.setHeight(px)` if you would
rather compute it). An interactive app (below) is the exception: its frame fills
the window and scrolls inside, so fixed bars, dialogs and `100vh` work.

## Interactive apps: more tables, saving, screens

A page is view-only until its settings (the *manifest*) ask for more and a
person approves them in Jadawel. Without a manifest, everything above is all
there is. With one, the page can read several tables of the same workspace, add
and edit rows, and have screens with their own address.

Send the manifest as `app` in `create_page_view` or `update_page_view`:

```json
{
  "tables": [
    { "key": "customers", "table_id": 12, "rights": ["read", "add", "edit"] },
    { "key": "invoices", "table_id": 15, "fields": [101, 102], "rights": ["read"] }
  ],
  "screens": [
    { "key": "home", "title": "Home" },
    { "key": "invoices", "title": "Invoices" }
  ],
  "kit": true
}
```

- **It is a request.** Nothing you send grants anything. A person opens the page
  in Jadawel, reads "This app can read and add in Customers" and approves. Tell
  the user to do that, and ask only for the tables, fields and rights the page
  needs. Leaving a right out applies at once; asking for more waits again.
- The `app` in the answers of get_page_view and update_page_view says what is
  approved and whether a person still has to approve (`needs_approval`); a
  request that cannot be stored comes back as `app_error`. `url` is the page's own
  full-screen address for signed-in people: give it to the user.
- If the HTML is changed by someone without all the approved rights, or an earlier
  revision is restored, the tables stop until a person approves again. Switching
  external resources on always stops them.
- Leave `fields` out for every field the table has when it is approved. A field
  created later needs a new approval. `edit` needs `read`. There is no right to
  delete. With `add` but no `read`, `create` returns only the row's id and the
  values as you sent them, without a `version`.
- Each person still has only their own access: the page can never do something
  the person using it, or the person who approved it, may not do themselves.
- On a public link the page is view-only and gets `onData` only. Build it so it
  still makes sense then: check `jadawel.app.canSave` and `table.can`.

```js
await jadawel.ready
jadawel.app       // { id, name, locale, dir, user: { name } | null, canSave,
                  //   reason, reasonText, screens, fullScreen }
const customers = jadawel.table('customers')
customers.can     // { read, add, edit } for the person looking at the page
customers.fields  // [{ id, name, type, order, primary, readOnly,
                  //    options?, linkTable?, includeTime?, decimals? }]

const { rows, count } = await customers.list({
  search: 'riyadh',
  filters: [{ field: 'Status', op: 'equal', value: 'Open' }],
  sort: [{ field: 'Created', dir: 'desc' }],
  page: 1,
  size: 50,       // at most 200
})
const row = await customers.get(rows[0].id)
const added = await customers.create({ Name: 'Noura', Status: 'Open' })
const saved = await customers.update(row, { Status: 'Closed' })
customers.onChange(() => reload())
```

- `count` is every matching row, not the length of `rows`. Totals over a page of
  rows are partial: say so, or fetch every page.
- `filters` must all match. `op` is one of equal, not_equal, contains,
  higher_than, lower_than, empty, not_empty, link_row_has (value: a row id).
  A field the page cannot see is refused like one that does not exist.
- Values are written in the simple form: text, number or numeric string,
  boolean, ISO date, the option's name or id for a select, row ids for a link,
  `null` to clear. `file` fields arrive without an address and are read-only
  here.
- Rows are `{ id, order, version, values, raw }`. Pass the **row you read** to
  `update`: its version is how Jadawel notices that somebody changed it.
- Every failure rejects with an `Error` that has `code`, a `message` to show in
  the user's language, and sometimes `fields` (messages per field) or
  `current`. Codes: `not_allowed`, `conflict` (someone changed the row; nothing
  was written; `current` is how it is now — show it and let the person choose),
  `invalid`, `not_approved`, `rate_limited`, `offline`, `failed`.
- Disable a save button while its call is running. A lost answer is asked for
  again with the same request id, so a row is not added twice.

Screens have an address, so Back works and a link opens the same screen:

```js
jadawel.go('invoices', { customer: 5 })   // only screens from the manifest
jadawel.route                              // { screen: 'invoices', params: { customer: 5 } }
jadawel.onRoute(({ screen, params }) => show(screen, params))
```

`onRoute` fires once with the current screen and then on every change; `screen`
is the first one in the manifest when the address names none. Params are short
strings and whole numbers, and they end up in the address: no personal data.
"""
