<template>
  <div class="auth__wrapper mcp-authorize">
    <div class="auth__logo">
      <Logo />
    </div>
    <Error :error="error" />
    <div v-if="framed" class="mcp-authorize__card" data-test="mcp-framed">
      {{ $t('mcpAuthorize.framed') }}
    </div>
    <div
      v-else-if="!consent && !error.visible"
      class="mcp-authorize__card skeleton"
      data-test="mcp-loading"
    >
      <SkeletonBlock width="60%" height="24px" />
      <SkeletonBlock width="100%" height="36px" />
      <SkeletonBlock width="100%" height="160px" />
    </div>
    <template v-if="consent">
      <div class="mcp-authorize__card">
        <h1 class="mcp-authorize__title" data-test="mcp-title">
          {{ $t('mcpAuthorize.title', { client: consent.client_name }) }}
        </h1>
        <p v-if="consent.verified_host" data-test="mcp-verified">
          {{ $t('mcpAuthorize.verified', { host: consent.verified_host }) }}
        </p>
        <Alert v-else type="warning" data-test="mcp-unverified">
          {{ $t('mcpAuthorize.unverified') }}
        </Alert>
        <p class="mcp-authorize__hint" data-test="mcp-returns">
          {{ $t('mcpAuthorize.returns', { host: consent.redirect_host }) }}
        </p>
        <Alert
          v-if="consent.loopback_only"
          type="warning"
          data-test="mcp-loopback"
        >
          {{ $t('mcpAuthorize.loopback') }}
        </Alert>

        <Alert v-if="legacy" type="info-neutral" data-test="mcp-legacy">
          {{
            $t('mcpAuthorize.legacy', {
              name: legacy.name,
              workspace: legacy.workspace_name,
            })
          }}
        </Alert>
        <p
          v-else-if="!consent.workspaces.length"
          class="mcp-authorize__section"
          data-test="mcp-no-workspaces"
        >
          {{ $t('mcpAuthorize.noWorkspaces') }}
        </p>
        <template v-else>
          <FormGroup
            class="mcp-authorize__section"
            :label="$t('mcpAuthorize.workspace')"
            :helper-text="$t('mcpAuthorize.workspaceHelp')"
            small-label
            required
          >
            <Dropdown v-model="workspaceId" :show-search="false">
              <DropdownItem
                v-for="item in consent.workspaces"
                :key="item.id"
                :name="item.name"
                :value="item.id"
              />
            </Dropdown>
          </FormGroup>
          <McpToolPicker
            v-model="selectedTools"
            class="mcp-authorize__section"
            :tools="tools"
          />

          <section class="mcp-authorize__section" data-test="mcp-protection">
            <h2 class="mcp-authorize__heading">
              {{ $t('mcpAuthorize.protectedFields') }}
            </h2>
            <p
              v-if="connection"
              class="mcp-authorize__hint"
              data-test="mcp-protection-kept"
            >
              {{
                $t('mcpAuthorize.protectionKept', {
                  count: connection.protected_field_count,
                })
              }}
            </p>
            <ul
              v-if="connection && connection.protected_fields.length"
              class="mcp-authorize__field-names"
              data-test="mcp-protected-fields"
            >
              <li v-for="field in connection.protected_fields" :key="field.id">
                <template v-if="field.name">
                  <bdi>{{ field.name }}</bdi>
                  <span class="mcp-authorize__field-place"
                    ><bdi>{{ field.database_name }}</bdi> /
                    <bdi>{{ field.table_name }}</bdi></span
                  >
                </template>
                <template v-else>{{ $t('mcpAuthorize.hiddenField') }}</template>
              </li>
            </ul>
            <template v-if="!connection">
              <p class="mcp-authorize__hint">
                {{ $t('mcpAuthorize.protectionHelp') }}
              </p>
              <Button
                v-if="!choosingFields"
                type="secondary"
                icon="iconoir-lock"
                :loading="loadingDatabases"
                :disabled="loadingDatabases"
                data-test="mcp-choose-fields"
                @click="chooseFields"
                >{{ $t('mcpAuthorize.chooseFields') }}</Button
              >
              <McpProtectionFieldSelector
                v-else
                :key="workspaceId"
                v-model="protectedFields"
                class="mcp-authorize__fields"
                :databases="databases"
                @status="fieldsStatus = $event"
              />
            </template>
            <Alert
              v-if="connection && connection.paused"
              type="warning"
              class="mcp-authorize__exposure"
              data-test="mcp-paused"
            >
              <p>{{ $t('mcpAuthorize.paused') }}</p>
              <Checkbox
                v-model="confirmedResume"
                data-test="mcp-confirm-resume"
                >{{ $t('mcpAuthorize.confirmResume') }}</Checkbox
              >
            </Alert>
            <Alert
              v-if="protectsNothing"
              type="warning"
              class="mcp-authorize__exposure"
              data-test="mcp-exposure"
            >
              <p>
                {{
                  $t('mcpAuthorize.exposure', {
                    client: consent.client_name,
                    workspace: workspace.name,
                  })
                }}
              </p>
              <Checkbox
                v-model="confirmedExposure"
                data-test="mcp-confirm-exposure"
                >{{ $t('mcpAuthorize.confirmExposure') }}</Checkbox
              >
            </Alert>
          </section>
        </template>

        <p class="mcp-authorize__hint">{{ $t('mcpAuthorize.undo') }}</p>
        <div class="mcp-authorize__actions">
          <Button
            type="secondary"
            :disabled="answering"
            data-test="mcp-deny"
            @click="answer(false)"
            >{{ $t('mcpAuthorize.deny') }}</Button
          >
          <Button
            type="primary"
            :loading="answering"
            :disabled="answering || !canAllow"
            data-test="mcp-allow"
            @click="answer(true)"
            >{{ $t('mcpAuthorize.allow') }}</Button
          >
        </div>
      </div>
      <p class="mcp-authorize__signed-in" data-test="mcp-signed-in">
        {{ $t('mcpAuthorize.signedIn', { email: username }) }}
      </p>
    </template>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

import McpProtectionFieldSelector from '@jadawel/modules/arabase/mcp/components/McpProtectionFieldSelector'
import McpToolPicker from '@jadawel/modules/arabase/mcp/components/McpToolPicker'
import {
  authenticatedUnlessError,
  decodeRequest,
  isSafeRedirect,
} from '@jadawel/modules/arabase/mcp/consent'
import { databasesInWorkspace } from '@jadawel/modules/arabase/mcp/selection'
import ConnectionsService from '@jadawel/modules/arabase/mcp/services/connections'
import {
  allowedToolNames,
  readOnlyToolNames,
  toolsToGive,
} from '@jadawel/modules/arabase/mcp/tools'
import ApplicationService from '@jadawel/modules/core/services/application'
import { notifyIf } from '@jadawel/modules/core/utils/error'

definePageMeta({
  layout: 'login',
  middleware: ['settings', authenticatedUnlessError],
})

const route = useRoute()
const { $client, $store: store } = useNuxtApp()
const { t } = useI18n()

useHead({ title: t('mcpAuthorize.pageTitle') })

// Another site must not be able to show this page inside its own and trick the
// person into pressing Allow. The proxy sets the same headers.
if (import.meta.server) {
  useResponseHeader('Content-Security-Policy').value = "frame-ancestors 'none'"
  useResponseHeader('X-Frame-Options').value = 'DENY'
}

const query = decodeRequest(route.params.request)

// Only the code of an error is read from the address, so a link can't put its own
// words on this page.
const REQUEST_ERRORS = {
  unknown_client: 'mcpAuthorize.unknownClient',
  client_rejected: 'mcpAuthorize.clientRejected',
  invalid_target: 'mcpAuthorize.invalidTarget',
  legacy_endpoint_not_found: 'mcpAuthorize.legacyNotFound',
  ERROR_MCP_CONSENT_IMPERSONATED: 'mcpAuthorize.impersonated',
}
const ANSWER_ERRORS = {
  legacy_endpoint_not_found: 'mcpAuthorize.legacyNotFound',
  ERROR_MCP_CONSENT_IMPERSONATED: 'mcpAuthorize.impersonated',
  ERROR_MCP_CONNECTION_CHANGED: 'mcpAuthorize.connectionChanged',
  ERROR_MCP_CONNECTION_NEEDS_REVIEW: 'mcpAuthorize.needsReview',
  ERROR_MCP_TOOLS_NOT_AVAILABLE: 'mcpAuthorize.connectionChanged',
  ERROR_MCP_PROTECTION_NOT_READY: 'mcpProtection.notReadyDescription',
}

const error = ref({ visible: false, title: '', message: '' })
const framed = ref(false)
const answering = ref(false)

const workspaceId = ref(null)
const selectedTools = ref([])
const choosingFields = ref(false)
const loadingDatabases = ref(false)
const databases = ref([])
const protectedFields = ref([])
const fieldsStatus = ref({ loading: false, error: false })
const confirmedExposure = ref(false)
const confirmedResume = ref(false)

function showError(title, message) {
  error.value = { visible: true, title: t(title), message: t(message) }
}

function requestErrorMessage(code) {
  return Object.hasOwn(REQUEST_ERRORS, code)
    ? REQUEST_ERRORS[code]
    : 'mcpAuthorize.invalidMessage'
}

if (route.query.error) {
  showError('mcpAuthorize.invalid', requestErrorMessage(route.query.error))
} else if (!query) {
  showError('mcpAuthorize.invalid', 'mcpAuthorize.invalidMessage')
}

// Only in the browser, because the frame check needs it and the choices below are
// made when the answer arrives.
const { data: consent, refresh } = useAsyncData(
  `mcp-consent-${route.params.request}`,
  async () => {
    if (route.query.error || !query) {
      return null
    }
    // After a login inside a frame the router comes here without loading the page,
    // so the headers above were never checked.
    if (window.top !== window.self) {
      framed.value = true
      return null
    }
    try {
      const { data } = await ConnectionsService($client).fetchConsent(query)
      // The workspace the app already has, so signing in again keeps it there.
      const preferred =
        data.workspaces.find((item) => item.id === workspaceId.value) ||
        data.workspaces.find((item) => item.connection) ||
        data.workspaces[0]
      workspaceId.value = preferred?.id ?? null
      startWith(data, preferred)
      return data
    } catch (e) {
      const response = e.response
      if (!response || response.status >= 500 || response.status === 429) {
        showError('mcpAuthorize.loadFailed', 'mcpAuthorize.loadFailedMessage')
      } else {
        showError(
          'mcpAuthorize.invalid',
          requestErrorMessage(response.data?.error)
        )
      }
      return null
    }
  },
  { server: false }
)

const legacy = computed(() => consent.value?.legacy_endpoint || null)
const workspace = computed(() =>
  consent.value?.workspaces.find((item) => item.id === workspaceId.value)
)
const tools = computed(() =>
  toolsToGive(consent.value?.tools || [], workspace.value?.read_only)
)
const connection = computed(() => workspace.value?.connection || null)
const username = computed(() => store.getters['auth/getUsername'])

const protectsNothing = computed(() =>
  connection.value
    ? connection.value.protected_field_count === 0
    : protectedFields.value.length === 0
)
const canAllow = computed(
  () =>
    Boolean(legacy.value) ||
    (Boolean(workspace.value) &&
      selectedTools.value.length > 0 &&
      (!protectsNothing.value || confirmedExposure.value) &&
      (!connection.value?.paused || confirmedResume.value) &&
      !fieldsStatus.value.loading &&
      !fieldsStatus.value.error)
)

/**
 * An existing connection starts with the tools it has, so signing in again never
 * gives an app more than before without the person choosing it. A new one starts
 * with reading only.
 */
function startWith(data, chosen) {
  selectedTools.value = chosen?.connection
    ? allowedToolNames(
        toolsToGive(data.tools, chosen.read_only),
        chosen.connection.allowed_tools
      )
    : readOnlyToolNames(data.tools)
  choosingFields.value = false
  databases.value = []
  protectedFields.value = []
  fieldsStatus.value = { loading: false, error: false }
  confirmedExposure.value = false
  confirmedResume.value = false
}

watch(workspaceId, () => {
  if (consent.value) {
    startWith(consent.value, workspace.value)
  }
})

async function chooseFields() {
  const id = workspaceId.value
  loadingDatabases.value = true
  try {
    const { data } = await ApplicationService($client).fetchAll(id)
    if (id === workspaceId.value) {
      databases.value = databasesInWorkspace(data, id)
      choosingFields.value = true
    }
  } catch (e) {
    notifyIf(e, 'application')
  } finally {
    loadingDatabases.value = false
  }
}

function values(allow) {
  if (!allow || legacy.value) {
    return { query, allow }
  }
  return {
    query,
    allow,
    workspace_id: workspaceId.value,
    tools: selectedTools.value,
    // An existing connection keeps the fields it protects.
    protected_field_ids: connection.value
      ? null
      : protectedFields.value.map((field) => field.id),
    confirm_empty_policy: protectsNothing.value && confirmedExposure.value,
    confirm_resume: Boolean(connection.value?.paused) && confirmedResume.value,
  }
}

async function answer(allow) {
  answering.value = true
  error.value = { visible: false, title: '', message: '' }
  try {
    const { data } = await ConnectionsService($client).answerConsent(
      values(allow)
    )
    if (!isSafeRedirect(data.redirect_url)) {
      answering.value = false
      showError('mcpAuthorize.failed', 'mcpAuthorize.invalidMessage')
      return
    }
    // Stays busy until the browser has left.
    window.location.assign(data.redirect_url)
  } catch (e) {
    answering.value = false
    const code = e.response?.data?.error
    showError(
      'mcpAuthorize.failed',
      Object.hasOwn(ANSWER_ERRORS, code)
        ? ANSWER_ERRORS[code]
        : 'mcpAuthorize.failedMessage'
    )
    if (ANSWER_ERRORS[code] === 'mcpAuthorize.connectionChanged') {
      await refresh()
    }
  }
}
</script>
