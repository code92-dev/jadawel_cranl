<template>
  <section class="mcp-connections">
    <h3 class="mcp-connections__title">{{ $t('mcpConnections.title') }}</h3>
    <p class="mcp-connections__text">{{ $t('mcpConnections.description') }}</p>
    <div v-if="loading" class="loading"></div>
    <Alert v-else-if="failed" type="error" data-test="mcp-connections-failed">
      {{ $t('mcpConnections.loadFailed') }}
      <template #actions>
        <Button type="secondary" @click="load">{{
          $t('mcpConnections.retry')
        }}</Button>
      </template>
    </Alert>
    <template v-else>
      <div class="mcp-connections__address">
        <code dir="ltr" data-test="mcp-address">{{ mcpUrl }}</code>
        <Button
          type="secondary"
          icon="iconoir-copy"
          data-test="mcp-copy-address"
          @click="copyAddress"
        >
          {{ $t('mcpConnections.copyAddress') }}
          <Copied ref="copied"></Copied>
        </Button>
      </div>
      <Expandable card class="mcp-connections__setup">
        <template #header="{ toggle, expanded }">
          <a class="mcp-connections__setup-toggle" @click="toggle">
            {{ $t('mcpConnections.setupTitle') }}
            <i
              :class="
                expanded ? 'iconoir-nav-arrow-down' : 'iconoir-nav-arrow-right'
              "
            ></i>
          </a>
        </template>
        <dl class="mcp-connections__steps">
          <template v-for="app in apps" :key="app.key">
            <dt>{{ app.name || $t('mcpConnections.setup.otherApp') }}</dt>
            <dd>
              {{ $t(`mcpConnections.setup.${app.key}`) }}
              <code
                v-if="app.key === 'claude'"
                class="mcp-connections__command"
                dir="ltr"
                >{{ claudeCodeCommand }}</code
              >
            </dd>
          </template>
        </dl>
      </Expandable>

      <p
        v-if="!connections.length"
        class="mcp-connections__text"
        data-test="mcp-no-connections"
      >
        {{ $t('mcpConnections.empty') }}
      </p>
      <article
        v-for="connection in connections"
        :key="connection.id"
        class="mcp-connections__item"
        :data-test="`mcp-connection-${connection.id}`"
      >
        <div class="mcp-connections__head">
          <strong class="mcp-connections__name">
            <bdi>{{ connection.client_name }}</bdi>
          </strong>
          <Badge
            v-if="connection.lifecycle_status !== 'active'"
            color="red"
            size="small"
            >{{ $t('mcpConnections.paused') }}</Badge
          >
          <Badge
            v-else-if="connection.signed_out"
            color="neutral"
            size="small"
            :data-test="`mcp-signed-out-${connection.id}`"
            >{{ $t('mcpConnections.signedOut') }}</Badge
          >
          <Badge v-else color="green" size="small">{{
            $t('mcpConnections.connected')
          }}</Badge>
        </div>
        <p class="mcp-connections__text">
          <bdi>{{ connection.workspace_name }}</bdi>
          ·
          {{
            connection.verified_host
              ? $t('mcpConnections.from', { host: connection.verified_host })
              : $t('mcpConnections.unverified')
          }}
          ·
          {{
            $t('mcpConnections.since', { date: formatDate(connection.created) })
          }}
        </p>
        <p class="mcp-connections__text">
          {{
            $t('mcpConnections.tools', {
              count: connection.allowed_tools.length,
            })
          }}
          ·
          <span
            :data-test="`mcp-protected-count-${connection.id}`"
            :class="{
              'mcp-connections__exposed': !connection.protected_field_count,
            }"
            >{{
              connection.protected_field_count
                ? $t('mcpConnections.protectedFields', {
                    count: connection.protected_field_count,
                  })
                : $t('mcpConnections.nothingProtected')
            }}</span
          >
        </p>
        <div class="mcp-connections__actions">
          <ButtonText
            type="secondary"
            icon="iconoir-tools"
            :data-test="`mcp-edit-tools-${connection.id}`"
            @click="editTools(connection)"
            >{{ $t('mcpConnections.editTools') }}</ButtonText
          >
          <ButtonText
            type="secondary"
            icon="iconoir-lock"
            :data-test="`mcp-edit-protection-${connection.id}`"
            @click="toggleProtection(connection)"
            >{{ $t('mcpConnections.editProtection') }}</ButtonText
          >
          <ButtonText
            type="secondary"
            icon="iconoir-undo"
            :data-test="`mcp-recent-changes-${connection.id}`"
            @click="toggleChanges(connection)"
            >{{ $t('mcpRecentChanges.action') }}</ButtonText
          >
          <ButtonText
            type="secondary"
            icon="iconoir-bin"
            :data-test="`mcp-disconnect-${connection.id}`"
            @click="confirmingId = connection.id"
            >{{ $t('mcpConnections.disconnect') }}</ButtonText
          >
        </div>
        <Alert
          v-if="confirmingId === connection.id"
          type="warning"
          class="mcp-connections__confirm"
        >
          {{
            $t('mcpConnections.disconnectQuestion', {
              client: connection.client_name,
            })
          }}
          <template #actions>
            <Button
              type="danger"
              :loading="disconnectingId === connection.id"
              :disabled="disconnectingId !== null"
              :data-test="`mcp-confirm-disconnect-${connection.id}`"
              @click="disconnect(connection)"
              >{{ $t('mcpConnections.disconnect') }}</Button
            >
            <Button
              type="secondary"
              :disabled="disconnectingId !== null"
              @click="confirmingId = null"
              >{{ $t('mcpConnections.keep') }}</Button
            >
          </template>
        </Alert>
        <div v-if="toolsId === connection.id" class="mcp-connections__editor">
          <McpToolPicker v-model="chosenTools" :tools="toolsFor(connection)" />
          <div class="mcp-connections__editor-actions">
            <Button type="secondary" @click="toolsId = null">{{
              $t('action.cancel')
            }}</Button>
            <Button
              type="primary"
              :loading="savingTools"
              :disabled="savingTools || !chosenTools.length"
              :data-test="`mcp-save-tools-${connection.id}`"
              @click="saveTools(connection)"
              >{{ $t('action.save') }}</Button
            >
          </div>
        </div>
        <McpProtectionPolicyEditor
          v-if="protectionId === connection.id"
          :endpoint="connection"
          :applications="applications"
          @cancel="protectionId = null"
          @saved="protectionSaved"
        />
        <McpRecentChanges
          v-if="changesId === connection.id"
          :endpoint-id="connection.id"
          :read-only="connection.read_only"
        />
      </article>
    </template>
  </section>
</template>

<script>
import McpProtectionPolicyEditor from '@jadawel/modules/arabase/mcp/components/McpProtectionPolicyEditor'
import McpRecentChanges from '@jadawel/modules/arabase/mcp/components/McpRecentChanges'
import McpToolPicker from '@jadawel/modules/arabase/mcp/components/McpToolPicker'
import ConnectionsService from '@jadawel/modules/arabase/mcp/services/connections'
import {
  allowedToolNames,
  toolsToGive,
} from '@jadawel/modules/arabase/mcp/tools'
import moment from '@jadawel/modules/core/moment'
import { notifyIf } from '@jadawel/modules/core/utils/error'
import { copyToClipboard } from '@jadawel/modules/database/utils/clipboard'

/** The AI apps that signed in to `/mcp`, one per app and workspace. */
export default {
  name: 'McpConnections',
  components: { McpProtectionPolicyEditor, McpRecentChanges, McpToolPicker },
  props: {
    applications: { type: Array, required: true },
  },
  data() {
    return {
      loading: true,
      failed: false,
      mcpUrl: '',
      connections: [],
      tools: [],
      toolsId: null,
      chosenTools: [],
      savingTools: false,
      protectionId: null,
      changesId: null,
      confirmingId: null,
      disconnectingId: null,
      apps: [
        { key: 'claude', name: 'Claude' },
        { key: 'chatgpt', name: 'ChatGPT' },
        { key: 'cursor', name: 'Cursor' },
        { key: 'other' },
      ],
    }
  },
  computed: {
    claudeCodeCommand() {
      return `claude mcp add --transport http jadawel ${this.mcpUrl}`
    },
  },
  mounted() {
    return this.load()
  },
  methods: {
    async load() {
      this.loading = true
      this.failed = false
      try {
        await this.fetch()
      } catch (error) {
        this.failed = true
      } finally {
        this.loading = false
      }
    },
    async fetch() {
      const { data } = await ConnectionsService(this.$client).fetchAll()
      this.mcpUrl = data.mcp_url
      this.connections = data.connections
      this.tools = data.tools
    },
    formatDate(date) {
      return moment.utc(date).local().format('L')
    },
    copyAddress() {
      copyToClipboard(this.mcpUrl)
      this.$refs.copied.show()
    },
    toolsFor(connection) {
      return toolsToGive(this.tools, connection.read_only)
    },
    editTools(connection) {
      this.protectionId = null
      this.changesId = null
      this.toolsId = this.toolsId === connection.id ? null : connection.id
      this.chosenTools = allowedToolNames(
        this.toolsFor(connection),
        connection.allowed_tools
      )
    },
    toggleProtection(connection) {
      this.toolsId = null
      this.changesId = null
      this.protectionId =
        this.protectionId === connection.id ? null : connection.id
    },
    toggleChanges(connection) {
      this.toolsId = null
      this.protectionId = null
      this.changesId = this.changesId === connection.id ? null : connection.id
    },
    async saveTools(connection) {
      this.savingTools = true
      try {
        const { data } = await ConnectionsService(this.$client).updateTools(
          connection.id,
          this.chosenTools
        )
        this.connections = this.connections.map((item) =>
          item.id === data.id ? data : item
        )
        this.toolsId = null
      } catch (error) {
        notifyIf(error)
      } finally {
        this.savingTools = false
      }
    },
    /** Reactivating a connection also signs the app out, so ask for its state. */
    async protectionSaved() {
      this.protectionId = null
      try {
        await this.fetch()
      } catch (error) {
        notifyIf(error)
      }
    },
    async disconnect(connection) {
      this.disconnectingId = connection.id
      try {
        await ConnectionsService(this.$client).disconnect(connection.id)
        this.connections = this.connections.filter(
          (item) => item.id !== connection.id
        )
        this.confirmingId = null
      } catch (error) {
        notifyIf(error)
      } finally {
        this.disconnectingId = null
      }
    },
  },
}
</script>
