| file | change | reason |
| ---- | ------ | ------ |
| `backend/src/jadawel/api/integrations/views.py` | Create, update, delete and move go through the new actions | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/api/data_sources/views.py` | Create, update, delete and move go through the new actions | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/api/elements/views.py` | Create, update, delete, duplicate and move go through the new actions | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/api/pages/views.py` | Create, update, delete and order go through the new actions | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/api/workflow_actions/views.py` | Create, update, delete and order go through the new actions | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/application_types.py` | A trashed login page is not exported | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/builder/apps.py` | Registers the action scopes, actions, trash types and restore operations | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/data_providers/data_provider_types.py` | A collection element whose data source is in the trash yields nothing | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/builder/data_sources/handler.py` | Restoring a name, orders that count the trash, a cleared cache, no reuse of a trashed integration | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/data_sources/models.py` | Orders count the trash; a name is unique among the data sources that are not in the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/data_sources/operations.py` | `RestoreDataSourceOperationType` | Restoring needs a permission |
| `backend/src/jadawel/contrib/builder/data_sources/service.py` | Delete moves to the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/elements/collection_field_types.py` | The actions of a removed table column go to the trash instead of being deleted | Undo brings the column back with its buttons |
| `backend/src/jadawel/contrib/builder/elements/element_types.py` | A trashed data source exposes no fields; `export_undo_values` for choice options and menu items; removed menu items keep their actions in the trash; a link to a trashed page stays editable | Something in the trash must not be shown, exposed or used; undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/elements/handler.py` | Trash and restore of an element with everything inside it, undo values, orders that count the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/elements/mixins.py` | `export_undo_values` for table columns and property options; removed columns run `after_remove` | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/elements/models.py` | Default manager leaves out elements in the trash or on a trashed page; `objects_and_trash` | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/builder/elements/operations.py` | `RestoreElementOperationType` | Restoring needs a permission |
| `backend/src/jadawel/contrib/builder/elements/receivers.py` | Links in table columns are reset when a page is permanently deleted, not when it is trashed | Restoring a page brings its links back |
| `backend/src/jadawel/contrib/builder/elements/registries.py` | Hooks `export_undo_values`, `prepare_undo_values` and `after_remove` | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/elements/service.py` | Delete moves to the trash; `element_moved` says where the element came from | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/pages/handler.py` | Page names and paths, order, import and shared page take the trash into account | A page can be created or duplicated while a trashed one has the same path |
| `backend/src/jadawel/contrib/builder/pages/job_types.py` | Duplicating goes through the action and refuses a trashed page | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/pages/last_viewed_types.py` | A trashed page is hidden from the last viewed list like other trashed things | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/builder/pages/models.py` | Default manager leaves out trashed pages; name and path are unique among the pages that are not in the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/pages/operations.py` | `RestorePageOperationType` | Restoring needs a permission |
| `backend/src/jadawel/contrib/builder/pages/receivers.py` | `page_deleted_forget_last_viewed` removed | The trash framework does it, and a restore brings it back |
| `backend/src/jadawel/contrib/builder/pages/service.py` | Delete moves to the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/workflow_actions/handler.py` | Orders count the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/contrib/builder/workflow_actions/models.py` | `trashed` with a database default, and managers that leave out what is in the trash | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/builder/workflow_actions/operations.py` | `RestoreBuilderWorkflowActionOperationType` | Restoring needs a permission |
| `backend/src/jadawel/contrib/builder/workflow_actions/service.py` | Delete and a change of type move the old action to the trash; the reorder signal says which element | Undo and redo in the application builder |
| `backend/src/jadawel/contrib/builder/workflow_actions/workflow_action_types.py` | A refresh action drops its data source when that is not part of the import | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/builder/ws/element/signals.py` | Events for restored elements, elements deleted together, and moved elements | An undo, or a change by somebody else, reaches every open editor |
| `backend/src/jadawel/contrib/builder/ws/signals.py` | Exports the reorder receiver | An undo, or a change by somebody else, reaches every open editor |
| `backend/src/jadawel/contrib/builder/ws/workflow_actions/signals.py` | New `workflow_actions_reordered` event | An undo, or a change by somebody else, reaches every open editor |
| `backend/src/jadawel/contrib/dashboard/data_sources/handler.py` | A new service does not reuse a trashed integration, and a data source without one can change type | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/contrib/integrations/core/service_types.py` | `get_undo_relations` for headers, query parameters and form data | Undoing a change of a data source or action, without secrets in the action log |
| `backend/src/jadawel/contrib/integrations/local_jadawel/mixins.py` | `get_undo_relations` for filters and sorts | Undoing a change of a data source or action, without secrets in the action log |
| `backend/src/jadawel/contrib/integrations/local_jadawel/service_types.py` | `get_undo_relations` for field mappings, skipping deleted fields; `build_queryset` refuses a trashed integration | Undoing a change of a data source or action, without secrets in the action log; something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/core/apps.py` | Registers the integration actions, trash type, restore operation and live events | Undo and redo in the application builder |
| `backend/src/jadawel/core/integrations/handler.py` | Orders count the trash; an import without integrations does not fail | Deleted things of an application can be restored |
| `backend/src/jadawel/core/integrations/models.py` | Orders count the trash | Deleted things of an application can be restored |
| `backend/src/jadawel/core/integrations/operations.py` | `RestoreIntegrationOperationType` | Restoring needs a permission |
| `backend/src/jadawel/core/integrations/registries.py` | `get_action_log_excluded_fields` | Secrets, and where they are sent, stay out of the action log |
| `backend/src/jadawel/core/integrations/service.py` | Delete moves to the trash; `put_back_values` for undo | Undoing a rename must not change the user an integration reads its data as |
| `backend/src/jadawel/core/services/handler.py` | A service whose integration is in the trash loads without it and refuses to run | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/core/services/registries.py` | `get_undo_relations` and `prepare_undo_relations`; the check on the application of an integration also works when the current one is in the trash | Undoing a change of a data source or action, without secrets in the action log |
| `backend/src/jadawel/core/user_sources/handler.py` | A user source whose integration is in the trash loads without it | Something in the trash must not be shown, exposed or used |
| `backend/src/jadawel/core/utils.py` | `extract_undo_redo_values`, ported | Undo and redo in the application builder |
| `web-frontend/locales/{en,ar}.json` | Name of an integration in the trash | Deleted things of an application can be restored |
| `web-frontend/modules/builder/collectionFieldTypes.js` | A link to a page in the trash is shown as an error | Something in the trash must not be shown, exposed or used |
| `web-frontend/modules/builder/components/PublicPageContent.vue` | A login page that is in the trash does not break the application | Something in the trash must not be shown, exposed or used |
| `web-frontend/modules/builder/components/elements/components/forms/general/LinkNavigationSelectionForm.vue` | Keeps the link to a page in the trash | The link works again after a restore |
| `web-frontend/modules/builder/components/event/WorkflowAction.vue` | The form is rebuilt when the action changes from outside | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/components/page/sidePanels/GeneralSidePanel.vue` | The form is rebuilt when the element changes from outside | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/components/page/sidePanels/StyleSidePanel.vue` | The form is rebuilt when the element changes from outside | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/components/page/sidePanels/VisibilitySidePanel.vue` | The form is rebuilt when the element changes from outside | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/elementTypeMixins.js` | An element keeps its link to a deleted data source | The link works again after a restore |
| `web-frontend/modules/builder/elementTypes.js` | Errors for links to a trashed page or data source | Something in the trash must not be shown, exposed or used |
| `web-frontend/modules/builder/eventTypes.js` | An event with a refresh of a trashed data source does not fail | Something in the trash must not be shown, exposed or used |
| `web-frontend/modules/builder/locales/{en,ar}.json` | Names of builder things in the trash | Deleted things of an application can be restored |
| `web-frontend/modules/builder/mixins/collectionElementForm.js` | An open form no longer clears the link to a deleted data source | The link works again after a restore |
| `web-frontend/modules/builder/mixins/elementSidePanel.js` | `elementRevision`, the key of the forms | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/realtime.js` | Handlers for restored, moved and reordered things, and data sources that change page | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/store/builderWorkflowAction.js` | Adding twice is harmless; ordering leaves other actions alone; counts outside changes | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/store/dataSource.js` | Adding twice is harmless; `applyUpdate` moves between pages | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/store/element.js` | Adding or deleting twice is harmless; `applyMove`; counts outside changes | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/builder/store/page.js` | Sets the undo scopes of the open page and the shared page; adding twice is harmless | Undo and redo in the application builder |
| `web-frontend/modules/builder/utils/params.js` | `navigationPageMissing` | Something in the trash must not be shown, exposed or used |
| `web-frontend/modules/builder/utils/undoRedoConstants.js` | The scope of the shared page | Undo and redo in the application builder |
| `web-frontend/modules/builder/workflowActionTypes.js` | A refresh of a trashed data source is an error and does nothing | Something in the trash must not be shown, exposed or used |
| `web-frontend/modules/core/components/trash/TrashEntry.vue` | Shows a readable name for builder things | Deleted things of an application can be restored |
| `web-frontend/modules/core/plugins/realTimeHandler.js` | Handlers for the four integration events | An undo, or a change by somebody else, reaches every open editor |
| `web-frontend/modules/core/store/integration.js` | Adding twice is harmless; moving to the end works | `getIntegrations.length` was the length of a function; an undo, or a change by somebody else, reaches every open editor |
| `backend/src/jadawel/contrib/builder/pages/handler.py` | Import skips an action whose column or menu item is gone | One such action made publishing and duplicating fail |
| `backend/src/jadawel/contrib/builder/elements/handler.py` | Duplicating an element skips such an action too | The same |
| `backend/src/jadawel/contrib/builder/elements/{registries,mixins,element_types}.py` | `get_event_uids`: the columns or menu items that start actions | A restore checks that what starts the action is still there |
| `backend/src/jadawel/contrib/builder/workflow_actions/models.py` | `get_event_uid` | The same |
| `backend/src/jadawel/contrib/builder/workflow_actions/handler.py` | `can_import_workflow_action` | Used by both imports above |
| `backend/src/jadawel/core/integrations/handler.py` | `get_imported_integration_id` | A user source can point at an integration that is not in the export |
| `backend/src/jadawel/core/user_sources/registries.py` | A user source is imported without an integration that was in the trash | It raised a KeyError |
| `web-frontend/modules/core/plugins/clientHandler.js` | Message for `ERROR_TRASH_ITEM_DISALLOWED` | A refused restore says why, in both languages |
| `web-frontend/locales/{en,ar}.json` | The texts of that message | The same |
