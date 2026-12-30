<template>
  <Expandable toggle-on-click>
    <template #header="{ expanded }">
      <div class="workflow-history__divider"></div>
      <div class="workflow-history__header">
        <img :src="historyIconPath" width="16" height="16" />
        <span class="workflow-history__header-title">
          {{ historyTitlePrefix }}{{ statusTitle }}
        </span>
        <span
          v-if="item.completed_on"
          :title="completedDate"
          class="workflow-history__header-date"
        >
          {{ humanCompletedDate }}
        </span>
        <Icon
          :icon="
            expanded ? 'iconoir-nav-arrow-down' : 'iconoir-nav-arrow-right'
          "
          type="secondary"
        />
      </div>
    </template>

    <template #default>
      <template v-if="item.status !== 'started'">
        <div
          v-if="!item.node_histories.length && item.message"
          class="workflow-history__message"
        >
          {{ item.message }}
        </div>
        <NodeHistory
          v-for="entry in entries"
          v-else
          :key="entry.key"
          :entry="entry"
          :depth="0"
        />
        <div class="workflow-history__run-time">
          {{ totalRunTimeMessage }}
        </div>
      </template>
      <template v-else>
        <NodeHistory
          v-for="entry in entries"
          :key="entry.key"
          :entry="entry"
          :depth="0"
        />
        <div class="workflow-history__run-time">
          {{ totalRunTimeMessage }}
        </div>
        <div
          v-if="item.cancellation_requested_on"
          class="workflow-history__cancel"
        >
          {{ $t('historySidePanel.cancelling') }}
        </div>
        <div v-else-if="canCancel" class="workflow-history__cancel">
          <a
            role="button"
            class="workflow-history__cancel-link"
            :class="{ 'workflow-history__cancel-link--disabled': cancelling }"
            @click="cancelRun()"
          >
            {{ $t('historySidePanel.cancelRun') }}
          </a>
        </div>
      </template>
    </template>
  </Expandable>
</template>

<script setup>
import { useStore } from 'vuex'
import moment from '@jadawel/modules/core/moment'
import { getUserTimeZone } from '@jadawel/modules/core/utils/date'
import { notifyIf } from '@jadawel/modules/core/utils/error'
import { ResponseErrorMessage } from '@jadawel/modules/core/plugins/clientHandler'

import historySuccessIcon from '@jadawel/modules/core/assets/images/history-success.svg?url'
import historyFailedIcon from '@jadawel/modules/core/assets/images/history-failed.svg?url'
import historyDisabledIcon from '@jadawel/modules/core/assets/images/history-disabled.svg?url'
import NodeHistory from '@jadawel/modules/automation/components/workflow/sidePanels/NodeHistory.vue'
import { buildHistoryTree } from '@jadawel/modules/arabase/automation/historyTree'

const app = useNuxtApp()
const store = useStore()

const workspace = inject('workspace')
const workflow = inject('workflow')

const props = defineProps({
  item: {
    type: Object,
    required: true,
  },
})

const now = ref(new Date())
let timer = null

const cancelling = ref(false)

/**
 * Whoever can update the workflow can cancel its runs.
 */
const canCancel = computed(() =>
  app.$hasPermission(
    'automation.workflow.update',
    workflow.value,
    workspace.value.id
  )
)

/**
 * Cancellation is cooperative: the backend records the request and the run
 * stops before its next node is dispatched. Until then the entry shows
 * "Cancelling..." and keeps its running timer. If the run finishes before the
 * cancellation takes effect, the backend answers that it is not running
 * anymore; the refetch then simply shows the terminal state. If somebody else
 * requested the cancellation first, the backend refuses this request: the
 * refetch shows the entry as cancelling and a toast makes clear that the
 * request isn't this user's, so the attribution can't be misread.
 */
const cancelRun = async () => {
  if (cancelling.value) return
  cancelling.value = true
  try {
    await store.dispatch('automationHistory/cancelWorkflowRun', {
      workflowId: workflow.value.id,
      workflowHistoryId: props.item.id,
    })
  } catch (error) {
    const code = error.handler?.code
    if (code === 'ERROR_AUTOMATION_WORKFLOW_HISTORY_NOT_RUNNING') {
      // Photo-finish: the run resolved first, the refetch shows its outcome.
    } else if (
      code ===
      'ERROR_AUTOMATION_WORKFLOW_HISTORY_CANCELLATION_ALREADY_REQUESTED'
    ) {
      error.handler.notifyIf(
        'automationWorkflow',
        new ResponseErrorMessage(
          app.$i18n.t('historySidePanel.cancellationAlreadyRequestedTitle'),
          app.$i18n.t('historySidePanel.cancellationAlreadyRequested')
        )
      )
    } else {
      notifyIf(error, 'automationWorkflow')
    }
  } finally {
    cancelling.value = false
  }
}

onUnmounted(() => {
  if (timer) clearInterval(timer)
})

watch(
  () => props.item.status,
  (status) => {
    if (status === 'started') {
      timer = setInterval(() => {
        now.value = new Date()
      }, 1000)
    } else if (timer) {
      clearInterval(timer)
      timer = null
    }
  },
  { immediate: true }
)

const statusTitle = computed(() => {
  switch (props.item.status) {
    case 'success':
      return app.$i18n.t('historySidePanel.statusSuccess')
    case 'error':
      return app.$i18n.t('historySidePanel.statusError')
    case 'started':
      return app.$i18n.t('historySidePanel.statusStarted')
    case 'cancelled':
      return app.$i18n.t('historySidePanel.statusCancelled')
    default:
      return app.$i18n.t('historySidePanel.statusDisabled')
  }
})

const completedDate = computed(() => {
  return moment
    .utc(props.item.completed_on)
    .tz(getUserTimeZone())
    .format('YYYY-MM-DD HH:mm:ss')
})

const humanCompletedDate = computed(() => {
  return moment.utc(props.item.completed_on).tz(getUserTimeZone()).fromNow()
})

const historyTitlePrefix = computed(() => {
  return props.item.is_test_run === true
    ? `[${app.$i18n.t('historySidePanel.testRun')}] `
    : ''
})

/**
 * The steps in the order they ran. Only those outside of a loop are rendered here,
 * NodeHistory renders the steps in its iterations.
 */
const entries = computed(() => buildHistoryTree(props.item.node_histories))

const historyIconPath = computed(() => {
  switch (props.item.status) {
    case 'success':
      return historySuccessIcon
    case 'error':
      return historyFailedIcon
    default:
      return historyDisabledIcon
  }
})

const totalRunTimeMessage = computed(() => {
  const start = new Date(props.item.started_on)

  if (props.item.status === 'started') {
    const deltaMs = now.value - start
    const deltaSeconds = deltaMs / 1000
    return app.$i18n.t('historySidePanel.running', {
      at: Math.floor(deltaSeconds),
    })
  } else {
    const end = new Date(props.item.completed_on)

    const deltaMs = end - start
    if (deltaMs < 1000) {
      return app.$i18n.t('historySidePanel.completedInLessThanSecond')
    } else {
      const deltaSeconds = deltaMs / 1000
      return app.$i18n.t('historySidePanel.completedInSeconds', {
        s: Math.floor(deltaSeconds),
      })
    }
  }
})
</script>
