# Pending PATCHES.md rows — automation steps (retry, wait)

Ported from Baserow 3.0.2 (free core: #5615, #5579, #5621) and
adapted. The parent of this branch merges these rows into `PATCHES.md`.

## Retry a step when it fails

| file | change | reason |
| ---- | ------ | ------ |
| `backend/src/jadawel/contrib/automation/nodes/{models,constants,types,registries,node_types}.py`, migration `automation/0033_node_error_policy` | `on_failure`, `max_retries` and `retry_condition` on a node; `has_error_policy` per node type; imported values are kept within their limits | A step can be retried when it fails |
| `backend/src/jadawel/contrib/automation/nodes/{handler,tasks}.py` | A failed attempt is recorded and the Celery task schedules the next one; the retry condition is evaluated on the result; duplicating a node mirrors integrations and services | Same |
| `backend/src/jadawel/contrib/automation/history/{models,handler,constants}.py`, `api/{nodes,workflows}/serializers.py` | `attempt` and status `retried` on a node history; the last result of a node counts | The history shows each try |
| `backend/src/jadawel/contrib/automation/{apps,automation_dispatch_context}.py`, `data_providers/data_provider_types.py` | The `current_node` data provider | The retry condition reads the result of its own step |
| `backend/src/jadawel/core/services/{exceptions,registries}.py` | `RuntimeDispatchException` and `RemoteBusyDispatchException`; a dispatch runs in a savepoint when its caller has a transaction | Only passing failures are retried, and a failed attempt leaves no changes behind (#5621) |
| `backend/src/jadawel/contrib/integrations/{core,slack,ai}/service_types.py` | Unreachable servers, timeouts, rate limits and AI provider errors raise those exceptions | Same |
| `web-frontend/modules/automation/{enums,plugin,nodeTypes,nodeTypeMixins,dataProviderTypes}.js`, `components/form/NodeErrorHandlingForm.vue`, `components/workflow/sidePanels/{NodeSidePanel,NodeHistory,WorkflowHistory}.vue`, `locales/{en,ar}.json` | The settings in the step panel; the history lists every try and every time a step ran, also while the run is in progress | Same |

## Wait step

| file | change | reason |
| ---- | ------ | ------ |
| `backend/src/jadawel/core/services/{types,registries}.py` | `PendingDispatch` in a `DispatchResult`, `ServiceType.resume_dispatch()`; fields that only instruct the runner are left out of the sample data | A service can go on later without holding a worker |
| `backend/src/jadawel/contrib/integrations/{apps.py,core/models.py,core/service_types.py}`, migration `integrations/0033_wait_service` | The `wait` service | The step itself |
| `backend/src/jadawel/contrib/automation/{apps.py,nodes/models.py,nodes/node_types.py,nodes/registries.py,nodes/constants.py,nodes/types.py}`, migrations `automation/0034_wait_node` and `0035_wait_node_waiting_index` | The `wait` node and `resume_dispatch()` of a node type | Same |
| `backend/src/jadawel/contrib/automation/nodes/{handler,tasks}.py` | A waiting node is stored and its task comes back at least every 10 minutes; overdue nodes get a new task with the rest of the run computed from the graph, also in a loop; the run time limit is checked before each node | A wait survives a restart, a deploy or an emptied Redis |
| `backend/src/jadawel/contrib/automation/history/{constants,models,handler,service}.py`, `api/workflows/serializers.py` | Status `waiting`, `resume_at`, `resume_state` and `iteration_path` of a node history, `halted` of a run; cancelling a waiting run ends it at once | Same |
| `backend/src/jadawel/contrib/automation/workflows/{handler,tasks,signals}.py`, `workflows/ws/signals.py` | The timeout sweep closes waiting nodes; waiting runs don't count as running for the rate limit and aren't cleaned up; a deleted run is ignored; the event `automation_workflow_dispatch_updated` | Same, and the history panel stays current |
| `backend/src/jadawel/config/settings/base.py`, `docker-compose.yml`, `docker-compose.no-caddy.yml`, `web-frontend/env-remap.mjs`, `web-frontend/modules/core/module.js` | `JADAWEL_AUTOMATION_WAIT_MAX_SECONDS` | The longest wait |
| `web-frontend/modules/integrations/{plugin.js,core/serviceTypes.js,core/components/services/CoreWaitServiceForm.vue,locales/{en,ar}.json}`, `web-frontend/modules/automation/{plugin,nodeTypes,realtime}.js`, `components/workflow/sidePanels/NodeHistory.vue`, `locales/{en,ar}.json` | The step in the editor, and until when it waits in the history | Same |

## Fixes after the review of retry and wait

| file | change | reason |
| ---- | ------ | ------ |
| `backend/src/jadawel/core/management/commands/locked_migrate.py` | An atomic migration waits at most 3 seconds for a lock; then all of `migrate` is tried again every 5 seconds, for at most 10 minutes | A migration that waits for a long transaction of the old version blocked everything else that used the table |
| migrations `automation/0034_wait_node`, `0035_wait_node_waiting_index` | The run is changed before its nodes; the index is dropped first if it exists, and also covers retries | No deadlock with a running step; an interrupted index can be made again |
| `backend/src/jadawel/contrib/automation/history/{handler,models}.py`, `workflows/handler.py` | A failed run with a waiting node can be stopped; `take_retry()`; `resume_state` is also kept for a retry | Stopping loops that wait after a failure; a retry is made only once |
| `backend/src/jadawel/contrib/automation/nodes/{handler,tasks,types,constants}.py` | `requeue_overdue_nodes` (was `requeue_overdue_waiting_nodes`) also makes lost retries; a wait refused for the time limit halts the run | A retry survives an emptied Redis; later items of a loop don't start in vain |
| `backend/src/jadawel/core/generative_ai/{exceptions,registries}.py`, `contrib/integrations/ai/service_types.py` | `TemporaryGenerativeAIPromptError` for timeouts, connection errors, 408, 429 and 5xx | Only those are retried, not a wrong key or an unusable answer |
| `backend/src/jadawel/core/services/exceptions.py`, `contrib/integrations/core/service_types.py` | `RemoteUnreachableDispatchException` for a refused SMTP connection and an unknown host | These are retried too |
| `web-frontend/modules/automation/components/workflow/sidePanels/WorkflowHistory.vue` | The stop link is shown for every run that can be stopped | Same as the first history row |
