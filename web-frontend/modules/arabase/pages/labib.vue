<template>
  <div class="auth__wrapper mcp-authorize">
    <div class="auth__logo">
      <Logo />
    </div>
    <div class="mcp-authorize__card" aria-live="polite">
      <template v-if="step === 'working'">
        <h1 class="mcp-authorize__title" data-test="labib-working">
          {{ $t(connects ? 'labib.connecting' : 'labib.signingIn') }}
        </h1>
        <div class="loading"></div>
      </template>

      <template v-else-if="step === 'switch'">
        <h1 class="mcp-authorize__title" data-test="labib-switch">
          {{ $t('labib.switchTitle') }}
        </h1>
        <p>{{ $t('labib.switchText', { labib: email, current: username }) }}</p>
        <div class="mcp-authorize__actions">
          <Button
            type="secondary"
            :disabled="busy"
            data-test="labib-stay"
            @click="stay"
            >{{ $t('labib.stay') }}</Button
          >
          <Button
            type="primary"
            :loading="busy"
            :disabled="busy"
            data-test="labib-use"
            @click="enter(true)"
            >{{ $t('labib.useLabib') }}</Button
          >
        </div>
      </template>

      <template v-else-if="step === 'sign_in'">
        <h1 class="mcp-authorize__title" data-test="labib-sign-in">
          {{ $t('labib.signInTitle') }}
        </h1>
        <p>{{ $t('labib.signInText', { email }) }}</p>
        <div class="mcp-authorize__actions">
          <Button
            type="primary"
            :disabled="busy"
            data-test="labib-go-sign-in"
            @click="signIn"
            >{{ $t('labib.signIn') }}</Button
          >
        </div>
      </template>

      <template v-else>
        <h1 class="mcp-authorize__title" data-test="labib-error">
          {{ $t('labib.failed') }}
        </h1>
        <p>{{ $t(message) }}</p>
        <div v-if="canRetry" class="mcp-authorize__actions">
          <Button
            type="primary"
            data-test="labib-retry"
            @click="enter(false)"
            >{{ $t('labib.retry') }}</Button
          >
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'

import {
  forgetArrival,
  takeArrival,
} from '@jadawel/modules/arabase/labib/arrival'
import LabibService from '@jadawel/modules/arabase/labib/service'
import {
  decodeRequest,
  isSafeRedirect,
} from '@jadawel/modules/arabase/mcp/consent'

/**
 * Where Labib sends someone who connects it, or who signs in to Jadawel with their
 * Labib account. Most people see it for a second: it only asks something when the
 * browser is signed in to another account, or when their own needs its password.
 * docs/LABIB_ACCOUNT.md.
 */
definePageMeta({
  layout: 'login',
  middleware: ['settings'],
})

const router = useRouter()
const { $client, $store: store } = useNuxtApp()
const { t } = useI18n()

useHead({ title: t('labib.pageTitle') })

// As on the consent page: another site must not show this one inside its own.
if (import.meta.server) {
  useResponseHeader('Content-Security-Policy').value = "frame-ancestors 'none'"
  useResponseHeader('X-Frame-Options').value = 'DENY'
}

const ERRORS = {
  ERROR_LABIB_PASS_INVALID: 'labib.passInvalid',
  ERROR_LABIB_ACCOUNT_UNAVAILABLE: 'labib.accountUnavailable',
  ERROR_MCP_CONSENT_IMPERSONATED: 'mcpAuthorize.impersonated',
}

const step = ref('working')
const busy = ref(false)
const email = ref('')
const message = ref('labib.passInvalid')
const canRetry = ref(false)
const arrival = ref(null)

const connects = computed(
  () => arrival.value === null || !!arrival.value.request
)
const username = computed(() => store.getters['auth/getUsername'])

function fail(text, retry = false) {
  message.value = text
  canRetry.value = retry
  step.value = 'error'
}

function leave(url) {
  forgetArrival(window.sessionStorage)
  window.location.assign(url)
}

const consentPage = () => `/mcp-authorize/${arrival.value.request}`

onMounted(() => {
  if (window.top !== window.self) {
    fail('mcpAuthorize.framed')
    return
  }
  arrival.value = takeArrival(window.location, window.sessionStorage)
  // The pass has no business in the address bar or the history.
  window.history.replaceState(window.history.state, '', '/labib')
  if (!arrival.value) {
    fail('labib.passInvalid')
    return
  }
  enter(false)
})

async function enter(switchAccount) {
  const { pass, request, next } = arrival.value
  const query = request ? decodeRequest(request) : null
  if (request && !query) {
    fail('mcpAuthorize.invalidMessage')
    return
  }
  busy.value = true
  if (!switchAccount) {
    step.value = 'working'
  }
  try {
    const { data } = await LabibService($client).enter({
      pass,
      query,
      switchAccount,
    })
    if (data.ask) {
      email.value = data.email
      step.value = data.ask
      busy.value = false
      return
    }
    if (data.session) {
      await store.dispatch('auth/forceLogoff')
      await store.dispatch('auth/loginWithData', { data: data.session })
    }
    if (data.redirect_url && !isSafeRedirect(data.redirect_url)) {
      fail('mcpAuthorize.invalidMessage')
      return
    }
    // Loads the page anew, so nothing of another account stays behind.
    leave(data.redirect_url || next)
  } catch (error) {
    busy.value = false
    const response = error.response
    if (response?.data?.error === 'ERROR_LABIB_NEEDS_CONSENT') {
      leave(consentPage())
    } else if (!response || response.status >= 500 || response.status === 429) {
      fail('labib.tryAgain', true)
    } else {
      const code = response.data?.error
      fail(
        Object.hasOwn(ERRORS, code)
          ? ERRORS[code]
          : 'mcpAuthorize.invalidMessage'
      )
    }
  }
}

/** Keeps the account they are in. Labib then asks there, like any other app. */
function stay() {
  leave(arrival.value.request ? consentPage() : arrival.value.next)
}

async function signIn() {
  busy.value = true
  await store.dispatch('auth/forceLogoff')
  await router.push({ name: 'login', query: { original: '/labib' } })
}
</script>
