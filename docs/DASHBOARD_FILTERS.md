# Dashboard filters

A filter is a widget that the person viewing a dashboard sets. The widgets linked to
it then show only matching data. The choice is that viewer's own: it is kept in the
page's address and nothing is saved.

## Using it

- **Editor:** _Add widget → Filters_, then pick a choice, text, number or date filter.
  In its settings, choose for each widget the field the filter looks at. A button links
  every other widget on the same table to the same field.
- **Viewer:** set it, clear it with its own ×, or use _Clear filters_ beside the title.
  Reloading the page or sending its address keeps the values.

| Type | Shows rows whose value | Fields it reads |
| ---- | ---------------------- | --------------- |
| Choice | is one of several, or exactly one | single and multiple select, checkbox |
| Text | contains, or is exactly (ignoring case) | text, long text, URL, email, phone |
| Number | is in a range, exactly, at least, at most | number, rating, autonumber, count, rollup |
| Date | is in a range, or on one day | date, created on, last modified |

Formula fields count as what they return. Links to other tables, files, people,
durations and lookups cannot be filtered by. Every widget that shows data can be linked:
key number, progress, chart, records list and upcoming dates. Text widgets and other
filters cannot, and the settings say so.

Choices are matched by **name**, because each table has select options of its own. One
filter can therefore change widgets on different tables that both have "Open".

## How it works

`FilterWidget` stores `filter_type`, `operator`, `date_format` and `targets`
(`[{widget_id, field_id}]`, one field per widget). The dispatch endpoints of a
dashboard, a public link and _My dashboards_ take an optional body:

```json
{ "filters": { "12": ["Open"], "13": { "from": "2026-01-01", "to": null } },
  "timezone": "Asia/Riyadh" }
```

`arabase/dashboard/filters/` reads the values, looks up the links and adds conditions
to the rows of the widget's service, through `DispatchContext.narrow_queryset`.

The client part is `web-frontend/modules/arabase/dashboard/filters.js` and the
dashboard store. In the address a value is `filter_<widget id>`: repeated for several
choices, `from..to` for a range.

## Rules

- The request names a filter and a value, never a field or a comparison. Those come
  from the saved widget.
- A filter only adds conditions. The widget's own filters and its view's still hold.
- An editor can only link a field they can see, on a table the linked widget reads.
- A link cannot be used while its field is in the trash, is of another type, belongs to
  another table, or is hidden from the integration's authorised user or from the viewer.
  It works again when that ends. The settings mark such a link.
- A widget never shows unfiltered data as if it were filtered. If a filter is set and its
  link to a widget cannot be used, the server refuses that widget's data
  (`ERROR_DASHBOARD_FILTER_NOT_APPLIED`) and the widget says so. The answer gives no
  reason, because that could name a hidden field.
- `link_state` tells each viewer which linked widgets the filter changes for them and
  which it cannot. A filter that can change none is switched off and holds no value, also
  when the address has one.
- A value that cannot be read is refused (`ERROR_DASHBOARD_FILTER_VALUE_INVALID`).
  Ignoring it would show everything, which looks like a filter that worked.
- A public link gets the ids of the linked widgets and the names of the choices, not
  which fields they are. Filtering by a field does not add it to what is returned.
- **What a link does reveal:** anyone who can open the dashboard can work out a linked
  field's values by trying them, even when no widget shows that field, and sees every
  option of a linked select field. The settings warn about this before sharing.

Days start at midnight in the field's own timezone if it sets one, otherwise in the
viewer's. The server renders a public page without knowing the viewer's, so the page
reads the widgets narrowed by a date once more after it loads.

## Copies

Duplicating, exporting, importing and templates point the links at the copied widgets
and, when the database comes along, the copied fields. Links to something that was not
copied are dropped. Undo and redo cover the filter's settings like any widget's.

## Not done

- A default value for every viewer.
- Linking a new widget to existing filters by itself.
- Sanad cannot create or change filters. It can read a dashboard that has one.
