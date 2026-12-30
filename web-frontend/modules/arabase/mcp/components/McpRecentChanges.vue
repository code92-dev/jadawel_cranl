<template>
  <section class="mcp-recent-changes">
    <p class="mcp-connections__text">
      {{ $t('mcpRecentChanges.description') }}
    </p>
    <div v-if="loading" class="loading"></div>
    <Alert v-else-if="failed" type="error" data-test="mcp-changes-failed">
      {{ $t('mcpRecentChanges.loadFailed') }}
      <template #actions>
        <Button type="secondary" @click="load">{{
          $t('mcpRecentChanges.retry')
        }}</Button>
      </template>
    </Alert>
    <template v-else>
      <Alert v-if="refusal" type="warning" data-test="mcp-change-refused">
        <template #title>{{ $t('mcpRecentChanges.refused.title') }}</template>
        {{ $t(`mcpRecentChanges.refused.${refusal}`) }}
      </Alert>
      <p
        v-if="!changes.length"
        class="mcp-connections__text"
        data-test="mcp-no-changes"
      >
        {{ $t('mcpRecentChanges.empty') }}
      </p>
      <ul v-else class="mcp-recent-changes__list">
        <li
          v-for="change in changes"
          :key="change.id"
          class="mcp-recent-changes__item"
          :data-test="`mcp-change-${change.id}`"
        >
          <div class="mcp-recent-changes__what">
            {{ describe(change.actions[0]) }}
            <template v-for="name in namesOf(change.actions[0])" :key="name">
              · <bdi>{{ name }}</bdi>
            </template>
            <template v-if="change.actions.length > 1">
              {{ ' ' + moreChanges(change.actions.length - 1) }}
            </template>
            <div class="mcp-recent-changes__when">
              {{ formatTime(change.created_on) }}
            </div>
          </div>
          <Badge v-if="change.undone" color="neutral" size="small">{{
            $t('mcpRecentChanges.undone')
          }}</Badge>
          <ButtonText
            v-if="!readOnly && (change.can_undo || change.can_redo)"
            type="secondary"
            :icon="change.can_undo ? 'iconoir-undo' : 'iconoir-redo'"
            :loading="replayingId === change.id"
            :disabled="replayingId !== null"
            :data-test="`mcp-replay-${change.id}`"
            @click="replay(change)"
            >{{
              change.can_undo
                ? $t('mcpRecentChanges.undo')
                : $t('mcpRecentChanges.redo')
            }}</ButtonText
          >
          <span
            v-else-if="!readOnly && !change.undone"
            class="mcp-recent-changes__when"
            >{{ $t('mcpRecentChanges.cannotUndo') }}</span
          >
        </li>
      </ul>
    </template>
  </section>
</template>

<script>
import RecentChangesService from '@jadawel/modules/arabase/mcp/services/recentChanges'
import moment from '@jadawel/modules/core/moment'
import { notifyIf } from '@jadawel/modules/core/utils/error'
import { counted } from '@jadawel/modules/core/utils/plural'

/** What an AI app changed through one MCP endpoint, with a way to undo it. */
export default {
  name: 'McpRecentChanges',
  props: {
    endpointId: { type: Number, required: true },
    /** They became a viewer since, so there is nothing here they can undo. */
    readOnly: { type: Boolean, required: false, default: false },
  },
  data() {
    return {
      loading: true,
      failed: false,
      changes: [],
      refusal: null,
      replayingId: null,
    }
  },
  mounted() {
    return this.load()
  },
  methods: {
    async load() {
      this.loading = true
      this.failed = false
      try {
        const { data } = await RecentChangesService(this.$client).fetch(
          this.endpointId
        )
        this.changes = data.changes
      } catch (error) {
        this.failed = true
      } finally {
        this.loading = false
      }
    },
    describe(action) {
      if (action.change === 'mcp_change_without_undo') {
        return this.$t(`mcpToolPicker.names.${action.tool}`)
      }
      const key = `mcpRecentChanges.changes.${action.change}`
      return this.$te(key)
        ? this.$t(key, { count: action.row_count })
        : this.$t('mcpRecentChanges.changes.other')
    },
    moreChanges(count) {
      return counted(this, 'mcpRecentChanges.more', count)
    },
    namesOf(action) {
      return [
        action.application_name,
        action.table_name,
        action.field_name || action.view_name,
      ].filter(Boolean)
    },
    formatTime(date) {
      return moment.utc(date).local().format('LT')
    },
    async replay(change) {
      this.replayingId = change.id
      this.refusal = null
      try {
        const { data } = await RecentChangesService(this.$client).replay(
          this.endpointId,
          change.id,
          change.can_undo ? 'undo' : 'redo'
        )
        this.changes = data.changes
        this.refusal = data.reason || null
      } catch (error) {
        notifyIf(error)
      } finally {
        this.replayingId = null
      }
    },
  },
}
</script>
