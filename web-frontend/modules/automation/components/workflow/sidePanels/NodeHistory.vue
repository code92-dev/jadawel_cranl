<template>
  <div
    class="node-history__header"
    :style="depth > 0 ? { marginInlineStart: '24px' } : {}"
  >
    <Expandable v-if="hasChildren" toggle-on-click>
      <template #header="{ expanded }">
        <div class="node-history__header-row">
          <div class="node-history__header-icon">
            <i :class="nodeIconClass"></i>
          </div>
          <div class="node-history__header-info">
            <div>
              <div
                class="node-history__header-info-type"
                :class="{
                  'node-history__header-info-type-error': status === 'error',
                }"
              >
                {{ nodeTypeLabel }}
              </div>
            </div>

            <div>
              <Icon
                :icon="
                  expanded
                    ? 'iconoir-nav-arrow-down'
                    : 'iconoir-nav-arrow-right'
                "
                type="secondary"
              />
            </div>
          </div>

          <div class="node-history__spacer"></div>

          <Badge rounded :color="badge.color" size="small">
            {{ $t(badge.label) }}
          </Badge>
        </div>
      </template>
      <template #default>
        <Expandable
          v-for="group in iterations"
          :key="group.iteration"
          toggle-on-click
        >
          <template #header="{ expanded }">
            <div
              class="node-history__header-row"
              :style="{ marginInlineStart: '48px' }"
            >
              <div class="node-history__header-info">
                <span
                  class="node-history__header-info-type"
                  :class="{
                    'node-history__header-info-type-error':
                      group.entries.some(hasError),
                  }"
                >
                  {{
                    $t('historySidePanel.runNumber', { n: group.iteration + 1 })
                  }}
                </span>
              </div>
              <div>
                <Icon
                  :icon="
                    expanded
                      ? 'iconoir-nav-arrow-down'
                      : 'iconoir-nav-arrow-right'
                  "
                  type="secondary"
                />
              </div>
            </div>
          </template>
          <template #default>
            <div class="node-history__nested-scroll">
              <div class="node-history__nested-scroll-inner">
                <NodeHistory
                  v-for="childEntry in group.entries"
                  :key="childEntry.key"
                  :entry="childEntry"
                  :depth="depth + 1"
                />
              </div>
            </div>
          </template>
        </Expandable>
      </template>
    </Expandable>

    <div v-else class="node-history__header-row">
      <div class="node-history__header-icon">
        <i :class="nodeIconClass"></i>
      </div>
      <div class="node-history__header-info">
        <div
          class="node-history__header-info-type"
          :class="{
            'node-history__header-info-type-error': status === 'error',
          }"
        >
          {{ nodeTypeLabel }}
        </div>

        <div class="node-history__header-show-result">
          <a
            ref="nodeResultButtonContextToggle"
            role="button"
            :title="$t('workflowNode.nodeOptions')"
            @click="openNodeResultButtonContext()"
          >
            <i class="jadawel-icon-more-vertical"></i>
          </a>
        </div>
      </div>

      <div class="node-history__spacer"></div>

      <Badge rounded :color="badge.color" size="small">
        {{ $t(badge.label) }}
      </Badge>
    </div>

    <div v-if="note" class="node-history-note">{{ note }}</div>

    <NodeHistoryTries v-if="entry.tries.length > 1" :tries="entry.tries" />

    <div v-else-if="nodeHistory.status === 'error'" class="node-history__error">
      <div class="node-history__error-info">
        {{ nodeHistory.message }}
      </div>

      <Expandable toggle-on-click>
        <template #header="{ expanded }">
          <div class="node-history__error-expand">
            <div class="node-history__error-expand-label">
              {{
                expanded
                  ? $t('historySidePanel.errorHideDetails')
                  : $t('historySidePanel.errorShowDetails')
              }}
            </div>

            <div>
              <Icon
                :icon="
                  expanded
                    ? 'iconoir-nav-arrow-down'
                    : 'iconoir-nav-arrow-right'
                "
                type="secondary"
              />
            </div>
          </div>
        </template>
        <template #default>
          <div class="node-history__error-expanded">
            {{ nodeHistory.message }}
          </div>
        </template>
      </Expandable>
    </div>

    <Context v-if="!hasChildren" ref="nodeResultButtonContext">
      <Button
        ref="nodeResultContextToggle"
        type="secondary"
        full-width
        :loading="loadingResult"
        :disabled="loadingResult"
        icon="iconoir-code-brackets node-history__show-result-button-icon"
        @click="showNodeResultModal"
      >
        {{ $t('historySidePanel.showResult') }}
      </Button>
    </Context>

    <SampleDataModal
      v-if="!hasChildren"
      ref="nodeResultModal"
      :sample-data="nodeResultData"
      :title="nodeTypeLabel"
    />
  </div>
</template>

<script setup>
import { ref } from 'vue'

import moment from '@jadawel/modules/core/moment'
import { getUserTimeZone } from '@jadawel/modules/core/utils/date'
import { notifyIf } from '@jadawel/modules/core/utils/error'
import AutomationHistoryService from '@jadawel/modules/automation/services/history'
import SampleDataModal from '@jadawel/modules/automation/components/sidebar/SampleDataModal'
import NodeHistoryTries from '@jadawel/modules/arabase/automation/components/NodeHistoryTries'
import {
  hasError,
  lastTry,
  statusBadge,
} from '@jadawel/modules/arabase/automation/historyTree'

const app = useNuxtApp()

const props = defineProps({
  /**
   * The entry of the step, as made by `buildHistoryTree`.
   */
  entry: {
    type: Object,
    required: true,
  },
  depth: {
    type: Number,
    default: 0,
  },
})

const nodeResultButtonContext = ref(null)
const nodeResultButtonContextToggle = ref(null)
const nodeResultModal = ref(null)

const nodeHistory = computed(() => lastTry(props.entry))

const nodeType = computed(() => {
  return app.$registry.get('node', nodeHistory.value.node_type)
})

const nodeIconClass = computed(() => {
  return nodeType.value.iconClass
})

const nodeTypeLabel = computed(() => {
  const baseLabel = nodeHistory.value.node_label || nodeType.value.name
  // Only has what is shown here, the rest is loaded when it's opened.
  const result = nodeHistory.value.result
  if (result.edge) {
    // Show which branch was taken.
    return `${baseLabel} (${result.edge?.label || app.$i18n.t('nodeType.defaultEdgeLabelFallback')})`
  }
  return baseLabel
})

const nodeResultData = computed(() => {
  // Since the SampleDataModal is only shown for final nodes (not nodes with
  // children), the history will only ever have just one result.
  const result = loadedResult.value

  if (result?._error) {
    return result._error
  }
  if (nodeType.value.serviceType.returnsList && result?.results) {
    return result.results
  }
  return result
})

const status = computed(() =>
  hasError(props.entry) ? 'error' : nodeHistory.value.status
)

const badge = computed(() => statusBadge(status.value))

/**
 * Until when the step waits, why it was stopped while it waited, or that the run went
 * back to an earlier step.
 */
const note = computed(() => {
  const { status, resume_at: resumeAt, message } = nodeHistory.value
  if (status === 'waiting' && resumeAt) {
    return app.$i18n.t('automationRun.waitingUntil', {
      time: moment
        .utc(resumeAt)
        .tz(getUserTimeZone())
        .format('YYYY-MM-DD HH:mm:ss'),
    })
  }
  if (nodeHistory.value.result?.went_back) {
    return app.$i18n.t('automationRun.wentBack')
  }
  return status === 'cancelled' ? message : null
})

const iterations = computed(() => props.entry.iterations)

const hasChildren = computed(() => iterations.value.length > 0)

const openNodeResultButtonContext = () => {
  if (nodeResultButtonContext.value && nodeResultButtonContextToggle.value) {
    nodeResultButtonContext.value.toggle(
      nodeResultButtonContextToggle.value,
      'bottom',
      'left',
      0
    )
  }
}

const loadedResult = ref({})
const loadingResult = ref(false)

const showNodeResultModal = async () => {
  loadingResult.value = true
  try {
    const { data } = await AutomationHistoryService(
      app.$client
    ).getNodeHistoryResult(nodeHistory.value.id)
    loadedResult.value = data.result
    nodeResultModal.value?.show()
  } catch (error) {
    notifyIf(error, 'automationWorkflow')
  } finally {
    loadingResult.value = false
  }
}
</script>
