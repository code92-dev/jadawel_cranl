<template>
  <form @submit.prevent @keydown.enter.prevent>
    <FormGroup
      small-label
      required
      :label="$t('coreWaitServiceForm.secondsLabel')"
      :helper-text="
        $t('coreWaitServiceForm.secondsHelper', { hours: maxHours })
      "
    >
      <InjectedFormulaInput
        v-model="values.seconds"
        :placeholder="PLACEHOLDER"
      />
    </FormGroup>
  </form>
</template>

<script>
import form from '@jadawel/modules/core/mixins/form'
import InjectedFormulaInput from '@jadawel/modules/core/components/formula/InjectedFormulaInput'

// An hour. The same in every language.
const PLACEHOLDER = '3600'

export default {
  name: 'CoreWaitServiceForm',
  components: { InjectedFormulaInput },
  mixins: [form],
  data() {
    return {
      allowedValues: ['seconds'],
      values: { seconds: {} },
    }
  },
  computed: {
    PLACEHOLDER: () => PLACEHOLDER,
    /** The longest wait the backend accepts, in hours. */
    maxHours() {
      const hours = this.$config.public.automationWaitMaxSeconds / 3600
      return Math.round(hours * 100) / 100
    },
  },
}
</script>
