"""What an assistant needs to know to use the page kit (`jadawel.ui`).

Appended to the runtime contract that `get_page_view` returns. The example is
run by `web-frontend/test/unit/arabase/kit/pageKit.spec.js`, so it cannot drift
away from the kit.
"""

KIT_GUIDE = """
## The kit: `jadawel.ui`

For an app with lists, forms and screens, ask for the kit (`"kit": true` in the
manifest) instead of writing those yourself. It is already on the page: import
nothing. It brings Arabic and English, right-to-left, light and dark, phone
layout, keyboard use, loading, empty and error states, view-only mode, double
clicks, lost connections and "someone else changed this row". For a poster or a
report, plain HTML with `onData` is still the better choice.

It works like React, without JSX: `h(Component, props, ...children)`.

```html
<!doctype html>
<html lang="ar" dir="rtl">
<head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body>
<div id="app"></div>
<script>
const { h, render, useState, useTable, useRows, useRow, sum, go, today, tr, fmt,
  AppShell, Screen, Table, Form, Details, Dialog, Card, Grid, Stats, StatCard,
  Chart, Button, ErrorNotice, Loading } = jadawel.ui

const TaskDialog = ({ row, onClose }) =>
  h(Dialog, { title: row ? tr('تعديل المهمة', 'Edit task') : tr('مهمة جديدة', 'New task'), onClose },
    h(Form, {
      table: useTable('tasks'),
      row,                                         // leave out to add a row
      values: { Status: 'Open', Due: today(7) },   // starting values of a new row
      fields: [
        { field: 'Title', required: true, full: true },
        { field: 'Project', single: true },        // link to a table: one row
        'Due', 'Status',
        { field: 'Hours', hint: tr('تقديريًا', 'An estimate') },
      ],
      validate: (v) => Number(v.Hours) < 0 && { Hours: tr('لا يقل عن صفر.', 'Not below zero.') },
      onSaved: onClose,
      onCancel: onClose,
    }))

const Home = () => {
  const table = useTable('tasks')
  const all = useRows(table, { all: true })        // every row, up to 1000
  const [open, setOpen] = useState(null)
  if (all.error) return h(ErrorNotice, { error: all.error, onRetry: all.reload })
  const count = (status) => all.rows.filter((r) => r.values.Status?.value === status).length
  return h(Screen, {
      title: tr('المهام', 'Tasks'),
      actions: table.can.add &&
        h(Button, { kind: 'primary', icon: 'plus', onClick: () => setOpen({}) }, tr('مهمة جديدة', 'New task')),
    },
    h(Stats, null,
      h(StatCard, { label: tr('مفتوحة', 'Open'), loading: all.loading, value: fmt.number(count('Open')) }),
      h(StatCard, { label: tr('الساعات', 'Hours'), loading: all.loading, value: fmt.number(sum(all.rows, 'Hours')),
        hint: all.complete ? '' : tr('من أول 1000 صف', 'From the first 1,000 rows') })),
    h(Card, { title: tr('حسب الحالة', 'By status') },
      h(Chart, { type: 'donut', label: tr('المهام حسب الحالة', 'Tasks by status'),
        data: ['Open', 'Done'].map((label) => ({ label, value: count(label) })) })),
    h(Table, {
      table,
      columns: ['Title', 'Project', 'Due', 'Status'],
      filters: ['Status', 'Project', 'Due'],
      sort: [{ field: 'Due', dir: 'asc' }],
      onRowClick: (row) => go('task', { id: row.id }),
    }),
    open && h(TaskDialog, { onClose: () => setOpen(null) }))
}

const Task = ({ params }) => {
  const table = useTable('tasks')
  const { row, error, reload } = useRow(table, params.id)
  const [editing, setEditing] = useState(false)
  if (error) return h(Screen, { title: tr('المهمة', 'Task'), back: 'home' }, h(ErrorNotice, { error, onRetry: reload }))
  if (!row) return h(Loading)
  return h(Screen, {
      title: row.values.Title, back: 'home',
      actions: table.can.edit && h(Button, { icon: 'edit', onClick: () => setEditing(true) }, tr('تعديل', 'Edit')),
    },
    h(Card, null, h(Details, { table, row, fields: ['Project', 'Due', 'Status', 'Hours'] })),
    editing && h(TaskDialog, { row, onClose: () => setEditing(false) }))
}

render(h(AppShell, {
  title: tr('المهام', 'Tasks'),
  screens: [
    { key: 'home', title: tr('المهام', 'Tasks'), icon: 'home', view: Home },
    { key: 'task', title: tr('المهمة', 'Task'), nav: false, parent: 'home', view: Task },
  ],
}))
</script>
</body>
</html>
```

Its manifest: `{ "kit": true, "tables": [{ "key": "tasks", "table_id": 31,
"rights": ["read", "add", "edit"] }, { "key": "projects", "table_id": 30,
"rights": ["read"] }], "screens": [{ "key": "home", "title": "Tasks" }, { "key":
"task", "title": "Task" }] }`

Four rules that keep an app working:

- **Every screen you `go` to is in the manifest's `screens`**, with the same key as
  in `AppShell`. Any other key does nothing.
- **A linked table is in `tables` too**, with at least `read`; otherwise its rows
  cannot be searched and chosen in a form.
- **Field names and options are exact**, as the schema lists them, in the table's
  own language. Labels can differ: `{ field: 'Due', label: tr('الموعد', 'Due') }`.
- **Hooks run at the top of a component**, before any `return`, never in a condition.

### Data

- `useTable(key)`: the table handle. Without access, the screen explains it itself.
- `useRows(table, { search, filters, sort, page, size })` →
  `{ rows, count, loading, error, reload }`. With `{ all: true }` it reads every
  page up to 1000 rows (`max` changes that); `complete` is false when there are
  more, and then a total is partial: say so. `useRow(table, id)` → `{ row, … }`.
  Both load again after any save or refresh.
- `filters` are `{ field, op, value }` as in `table.list` above.
- `useRoute()` → `{ screen, params }`; `go(screen, params)`; `useApp()` → `jadawel.app`.
- `sum(rows, 'Field')`, `num(value)` (numbers arrive as text), `today(days)` →
  `'2026-01-31'`, `tr(arabic, english)`.
- `fmt.number(v, decimals)`, `fmt.money(v, currency)` (Saudi riyal by default),
  `fmt.compact(v)`, `fmt.date(v)`, `fmt.month('2026-01', short)`, `fmt.text(v)`.
- Also `useState, useEffect, useMemo, useRef, useCallback, useContext, useReducer,
  createContext, Fragment`.

### Components

- `AppShell { title, screens, theme }`: a screen is `{ key, title, icon, view, nav,
  parent }`; the first one is the start. `theme`: `auto` (default), `light`, `dark`.
- `Screen { title, subtitle, back, actions }`: `back` is a screen key or a function.
- `Table { table, columns, search, filters, where, sort, pageSize, onRowClick,
  action, empty, paging, onQueryChange }`. A column is a name or `{ field, label,
  render(value, row), sortable, align, phone }`; `phone: false` leaves it out on a
  phone; a column with `render` and no `field` shows anything. `where` is a fixed
  list of filters. `search` is true, false or the placeholder.
  `onQueryChange({ search, filters })` lets figures follow the list.
- `Form { table, row, fields, values, validate, onSaved(row), onCancel,
  submitLabel }`. A field is a name or `{ field, label, hint, required, full,
  single, placeholder, multiline, readOnly }`. Do not write your own save button,
  busy state or error handling. Read-only fields show as text.
- `Details { table, row, fields }`: labels and values. `Filters { table, fields,
  value, onChange }`: the filters without the table.
- `Dialog { title, onClose, wide }`: rendered means open. It asks before unsaved
  changes are lost.
- `Stats` holds `StatCard { label, value, hint, tone, loading, error, onClick }`;
  `tone` is good, warning or danger. `undefined` as value while loading.
- `Chart { type, data, label, format, height }`: bar, line or donut; `data` is
  `[{ label, value }]`. Several series: `data` is the labels and `series` is
  `[{ name, values }]`. `label` says what it shows.
- `Card { title, actions, flush }`, `Grid { min }`, `Button { kind, icon, small,
  onClick }` (primary, secondary, ghost, danger; busy while `onClick`'s promise
  runs), `Badge { option }` or `Badge { color }`, `Notice { tone, title }`,
  `EmptyState { title, text, icon, action }`, `ErrorNotice { error, onRetry }`,
  `Loading`, `Icon { name }`, `toast(text, { tone })`.
- Icons: home, users, receipt, table, chart, calendar, box, check, close, plus,
  search, filter, edit, alert, lock, phone, mail, settings, up, down, back, next.

### Making it good

- One primary button per screen. The first screen answers the person's daily
  question: two to four figures, one chart, one list.
- Show add and edit buttons only when `table.can.add` / `table.can.edit`.
- Your own CSS comes after the kit's and wins. Use its colours so dark mode keeps
  working: `var(--jd-ink)`, `--jd-muted`, `--jd-bg`, `--jd-surface`, `--jd-line`,
  `--jd-brand`, `--jd-brand-soft`, `--jd-good`, `--jd-danger`, `--jd-warning`. A new
  app is black, white and grey with touches of light blue: leave it so unless the
  person asks for a colour. To give the app another brand colour, set `--jd-brand`,
  `--jd-brand-strong`, `--jd-brand-soft`, `--jd-brand-ink` and `--jd-chart-1` on
  `:root`, and again on `:root[data-jd-theme='dark']`.
- There is no way to delete a row. A status such as "Cancelled" does that job.
"""
