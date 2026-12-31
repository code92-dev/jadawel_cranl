<template>
  <ol class="node-history-tries">
    <li
      v-for="history in tries"
      :key="history.id"
      class="node-history-tries__item"
    >
      <div class="node-history-tries__header">
        <span class="node-history-tries__title">
          {{ $t('automationRun.tryNumber', { n: history.attempt }) }}
        </span>
        <Badge rounded size="small" :color="statusBadge(history.status).color">
          {{ $t(statusBadge(history.status).label) }}
        </Badge>
      </div>
      <RunMessage
        v-if="history.message"
        class="node-history-tries__message"
        :history="history"
      />
    </li>
  </ol>
</template>

<script>
import RunMessage from '@jadawel/modules/arabase/automation/components/RunMessage'
import { statusBadge } from '@jadawel/modules/arabase/automation/historyTree'

/**
 * Every try of a step that was retried: when it failed, why, and how it ended.
 */
export default {
  name: 'NodeHistoryTries',
  components: { RunMessage },
  props: {
    tries: {
      type: Array,
      required: true,
    },
  },
  methods: { statusBadge },
}
</script>
