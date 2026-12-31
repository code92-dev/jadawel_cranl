<template>
  <div v-if="url" class="labib-login">
    <Button
      tag="a"
      type="secondary"
      size="large"
      full-width
      :href="url"
      data-test="labib-login"
    >
      {{ $t('labib.login') }}
    </Button>
    <div class="auth__separator">{{ $t('common.or') }}</div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'

import LabibService from '@jadawel/modules/arabase/labib/service'
import { isRelativeUrl } from '@jadawel/modules/core/utils/url'

/**
 * Signing in with a Labib account. Shows nothing while this server has it off, or
 * when asking whether it is on fails: the password form below works either way.
 */
const props = defineProps({
  original: { type: String, default: null },
})

const { $client } = useNuxtApp()
const signInUrl = ref(null)

const url = computed(() => {
  if (!signInUrl.value) {
    return null
  }
  const target = new URL(signInUrl.value)
  if (props.original && isRelativeUrl(props.original)) {
    target.searchParams.set('next', props.original)
  }
  return target.toString()
})

onMounted(async () => {
  try {
    const { data } = await LabibService($client).fetchSignIn()
    signInUrl.value = data.sign_in_url
  } catch {
    signInUrl.value = null
  }
})
</script>
