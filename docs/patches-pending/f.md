| File | Change | Reason |
| ---- | ------ | ------ |
| `backend/src/jadawel/core/services/dispatch_context.py` | `DispatchContext.narrow_queryset()`, which returns the rows unchanged | Hook that lets a dashboard's filters narrow the rows a service reads (docs/DASHBOARD_FILTERS.md) |
| `backend/src/jadawel/contrib/integrations/local_jadawel/mixins.py` | `get_table_queryset` calls that hook after the service's own filters | One place that every row, aggregate, chart and upcoming-dates service goes through |
| `backend/src/jadawel/contrib/dashboard/data_sources/dispatch_context.py` | Carries the viewer's filter values and timezone and applies them in `narrow_queryset` | Dashboard filters |
| `backend/src/jadawel/contrib/dashboard/api/data_sources/views.py` | The dispatch endpoint reads an optional `filters` and `timezone` body; a value it can't read is a 400 | Dashboard filters |
| `backend/src/jadawel/contrib/dashboard/api/data_sources/errors.py` | `ERROR_DASHBOARD_FILTER_VALUE_INVALID` | The error above |
| `backend/src/jadawel/contrib/dashboard/widgets/registries.py` | `WidgetType.prepare_values()` and `after_widgets_imported()`, which do nothing by default | A filter's links must be checked against what the saving user may see, and mapped once every imported widget exists |
| `backend/src/jadawel/contrib/dashboard/widgets/service.py` | Create and update call `prepare_values()` | As above; undo and redo go through it too |
| `backend/src/jadawel/contrib/dashboard/application_types.py` | `import_serialized` calls `after_widgets_imported()` for each widget at the end | As above; used by duplicate, import and templates |
| `web-frontend/modules/dashboard/store/dashboardApplication.js` | Filter values and their actions; the dispatch request carries them; a late answer no longer replaces the last one; a widget that was created or deleted elsewhere is added or removed safely | Dashboard filters. Core's `widget_created` handler crashed, so an undone delete only showed after a reload |
| `web-frontend/modules/dashboard/services/dataSource.js` | `dispatch()` takes a body | Dashboard filters |
| `web-frontend/modules/dashboard/realtime.js` | `widget_created` calls `handleWidgetCreated` | The crash above |
| `web-frontend/modules/dashboard/pages/dashboard.vue` | Passes the address query to `fetchInitial` | Filter values are kept in the address |
| `backend/tests/jadawel/contrib/integrations/local_jadawel/test_mixins.py` | One mocked dispatch context gets the real `narrow_queryset` | A `Mock` answers the new hook with another mock instead of rows |
| `backend/src/jadawel/contrib/dashboard/api/data_sources/{errors,views}.py` | `ERROR_DASHBOARD_FILTER_NOT_APPLIED` | A widget must not show unfiltered data while a filter that is linked to it is set but can't be applied |
| `backend/src/jadawel/contrib/dashboard/api/widgets/views.py` | Passes the viewer in the widget serializer's context | What a filter can do depends on the fields its viewer may see |
