<template>
  <div class="run-steps">
    <div
      v-if="run.message && run.status !== 'started' && !failed && !isComplete"
      class="workflow-history__message"
    >
      <RunMessage :history="run" />
    </div>

    <NodeHistory
      v-for="entry in entries"
      :key="entry.key"
      :entry="entry"
      :depth="0"
    />

    <div v-if="failed" class="run-steps__more">
      {{ $t('automationRun.stepsFailed') }}
      <a role="button" class="run-steps__link" @click="refresh()">
        {{ $t('automationRun.tryAgain') }}
      </a>
    </div>
    <div v-else-if="total === null" class="run-steps__loading">
      <div class="loading"></div>
    </div>
    <div v-else-if="steps.length < total" class="run-steps__more">
      {{
        $t('automationRun.stepsShown', {
          shown: steps.length,
          total,
        })
      }}
      <div v-if="loadingMore" class="loading"></div>
      <a v-else role="button" class="run-steps__link" @click="loadMore()">
        {{ $t('automationRun.showMoreSteps') }}
      </a>
    </div>
  </div>
</template>

<script setup>
import AutomationHistoryService from '@jadawel/modules/automation/services/history'
import NodeHistory from '@jadawel/modules/automation/components/workflow/sidePanels/NodeHistory'
import RunMessage from '@jadawel/modules/arabase/automation/components/RunMessage'
import { buildHistoryTree } from '@jadawel/modules/arabase/automation/historyTree'

const app = useNuxtApp()

const props = defineProps({
  /**
   * A run of the list of runs, which doesn't have its steps.
   */
  run: {
    type: Object,
    required: true,
  },
})

const steps = ref([])
// How many steps the run has, null until the first ones are loaded.
const total = ref(null)
const failed = ref(false)
const loadingMore = ref(false)

let loadedPages = 1
// The id of the last request, to drop an answer that a newer request overtook.
let requestId = 0

/**
 * Loads these pages and passes their steps on, unless something newer was requested.
 */
const load = async (pages, apply) => {
  const id = ++requestId
  const service = AutomationHistoryService(app.$client)
  try {
    const answers = await Promise.all(
      pages.map((page) => service.getNodeHistories(props.run.id, page))
    )
    if (id !== requestId) return
    apply(answers.flatMap(({ data }) => data.results))
    total.value = answers[answers.length - 1].data.count
    failed.value = false
  } catch {
    if (id === requestId) failed.value = true
  } finally {
    if (id === requestId) loadingMore.value = false
  }
}

const refresh = () =>
  load(
    Array.from({ length: loadedPages }, (_, index) => index + 1),
    (results) => {
      steps.value = results
    }
  )

const loadMore = () => {
  loadingMore.value = true
  return load([loadedPages + 1], (results) => {
    loadedPages += 1
    steps.value = [...steps.value, ...results]
  })
}

/**
 * The steps in the order they ran. Only those outside of a loop are rendered here,
 * NodeHistory renders the steps in its iterations.
 */
const entries = computed(() => buildHistoryTree(steps.value))

// Then the message of the run is that of one of its steps.
const isComplete = computed(
  () =>
    total.value === null ||
    (total.value > 0 && steps.value.length >= total.value)
)

const isActive = (run) => run.status === 'started' || run.is_waiting

const signature = (run) =>
  [run.status, run.completed_on, run.is_waiting, run.node_history_count].join()

// The list is loaded again whenever any run of the workflow changes.
watch(
  () => props.run,
  (run, previous) => {
    if (isActive(run) || signature(run) !== signature(previous)) refresh()
  }
)

onMounted(refresh)
</script>
