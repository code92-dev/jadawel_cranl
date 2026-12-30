<template>
  <div class="node-error-handling-form">
    <div class="node-error-handling-form__title">
      {{ $t('nodeErrorHandlingForm.title') }}
    </div>
    <FormGroup
      :label="$t('nodeErrorHandlingForm.onFailureLabel')"
      small-label
      required
      class="margin-bottom-2"
    >
      <SegmentControl
        :segments="onFailureSegments"
        :active-index="onFailureIndex"
        size="small"
        @update:active-index="
          update({ on_failure: onFailureSegments[$event].value })
        "
      />
    </FormGroup>
    <template v-if="values.on_failure === NODE_ON_FAILURE.RETRY">
      <FormGroup
        :label="$t('nodeErrorHandlingForm.retriesLabel')"
        :helper-text="$t('nodeErrorHandlingForm.retriesHelp')"
        :error="v$.max_retries.$error"
        :error-message="v$.max_retries.$errors[0]?.$message"
        small-label
        required
        class="margin-bottom-2"
      >
        <FormInput
          :model-value="values.max_retries"
          :disabled="readOnly"
          :error="v$.max_retries.$error"
          :to-value="(value) => (value === '' ? null : parseInt(value, 10))"
          :min="NODE_RETRIES.MIN"
          :max="NODE_RETRIES.MAX"
          type="number"
          @update:model-value="update({ max_retries: $event })"
        />
      </FormGroup>
      <FormGroup
        v-if="supportsCondition"
        :label="$t('nodeErrorHandlingForm.conditionLabel')"
        :helper-text="$t('nodeErrorHandlingForm.conditionHelp')"
        small-label
        class="margin-bottom-2"
      >
        <InjectedFormulaInput
          :model-value="retryCondition"
          :enabled-modes="['advanced']"
          :placeholder="CONDITION_EXAMPLE"
          :disabled="readOnly"
          @update:model-value="update({ retry_condition: $event })"
        />
      </FormGroup>
    </template>
  </div>
</template>

<script setup>
import { computed, provide, reactive, watch } from 'vue'
import useVuelidate from '@vuelidate/core'
import {
  helpers,
  integer,
  maxValue,
  minValue,
  required,
} from '@vuelidate/validators'
import InjectedFormulaInput from '@jadawel/modules/core/components/formula/InjectedFormulaInput'
import {
  DATA_PROVIDERS_ALLOWED_RETRY_CONDITION,
  NODE_ON_FAILURE,
  NODE_RETRIES,
} from '@jadawel/modules/automation/enums'

/**
 * What happens when the step fails: the run stops, or the step is tried again. Only
 * the values that changed are emitted, like the forms of the services do.
 */
const props = defineProps({
  node: {
    type: Object,
    required: true,
  },
  readOnly: {
    type: Boolean,
    required: false,
    default: false,
  },
})

const emit = defineEmits(['values-changed'])

const { $i18n, $registry } = useNuxtApp()

const supportsCondition = computed(
  () => $registry.get('node', props.node.type).supportsRetryCondition
)

// Unlike the other formulas of the node, the retry condition can read its result.
provide('dataProvidersAllowed', DATA_PROVIDERS_ALLOWED_RETRY_CONDITION)

const nodeValues = () => ({
  on_failure: props.node.on_failure,
  max_retries: props.node.max_retries,
  retry_condition: props.node.retry_condition,
})

const CONDITION_EXAMPLE = "get('current_node.status_code') >= 500"

const values = reactive(nodeValues())

const rules = {
  max_retries: {
    required: helpers.withMessage($i18n.t('error.requiredField'), required),
    integer: helpers.withMessage($i18n.t('error.integerField'), integer),
    minValue: helpers.withMessage(
      $i18n.t('error.minValueField', { min: NODE_RETRIES.MIN }),
      minValue(NODE_RETRIES.MIN)
    ),
    maxValue: helpers.withMessage(
      $i18n.t('error.maxValueField', { max: NODE_RETRIES.MAX }),
      maxValue(NODE_RETRIES.MAX)
    ),
  },
}
const v$ = useVuelidate(rules, values, { $lazy: true })

// Another node was selected, or this one was replaced by an undo or another user.
watch(
  () => props.node,
  () => {
    Object.assign(values, nodeValues())
    v$.value.$reset()
  }
)

const onFailureSegments = computed(() => [
  {
    value: NODE_ON_FAILURE.STOP,
    label: $i18n.t('nodeErrorHandlingForm.stop'),
  },
  {
    value: NODE_ON_FAILURE.RETRY,
    label: $i18n.t('nodeErrorHandlingForm.retry'),
  },
])

const onFailureIndex = computed(() =>
  onFailureSegments.value.findIndex(({ value }) => value === values.on_failure)
)

// The simple mode turns what is typed into a text, and any text counts as true, so
// every try would be a failure. An empty condition comes in that mode from the API.
const retryCondition = computed(() => ({
  ...values.retry_condition,
  mode: values.retry_condition?.formula
    ? values.retry_condition.mode
    : 'advanced',
}))

const update = (changes) => {
  if (props.readOnly) {
    return
  }
  Object.assign(values, changes)
  if ('max_retries' in changes) {
    v$.value.max_retries.$touch()
    if (v$.value.max_retries.$invalid) {
      return
    }
  }
  emit('values-changed', changes)
}
</script>
