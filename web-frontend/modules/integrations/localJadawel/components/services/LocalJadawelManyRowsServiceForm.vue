<template>
  <form @submit.prevent>
    <LocalJadawelServiceForm
      :application="application"
      :service-type="serviceType"
      :default-values="defaultValues"
      :enable-view-picker="false"
      @values-changed="$emit('values-changed', $event)"
    />
    <FormGroup
      small-label
      required
      class="margin-bottom-2"
      :label="$t('localJadawelManyRowsServiceForm.rowsLabel')"
      :helper-text="helperText"
    >
      <InjectedFormulaInput
        v-model="values.rows"
        allow-node-selection
        :placeholder="$t('localJadawelManyRowsServiceForm.rowsPlaceholder')"
      />
    </FormGroup>
  </form>
</template>

<script>
import { counted } from '@jadawel/modules/core/utils/plural'
import form from '@jadawel/modules/core/mixins/form'
import InjectedFormulaInput from '@jadawel/modules/core/components/formula/InjectedFormulaInput'
import LocalJadawelServiceForm from '@jadawel/modules/integrations/localJadawel/components/services/LocalJadawelServiceForm'

/** The settings of the services that add or update many rows at once. */
export default {
  name: 'LocalJadawelManyRowsServiceForm',
  components: { InjectedFormulaInput, LocalJadawelServiceForm },
  mixins: [form],
  props: {
    application: { type: Object, required: true },
    serviceType: { type: Object, required: true },
  },
  emits: ['values-changed'],
  data() {
    return { allowedValues: ['rows'], values: { rows: {} } }
  },
  computed: {
    helperText() {
      return [
        this.$t('localJadawelManyRowsServiceForm.rowsHelper', {
          // Not in the text itself, where braces mean a placeholder. It's kept
          // left-to-right in Arabic.
          example: `\u2066${this.serviceType.rowsExample}\u2069`,
        }),
        counted(
          this,
          'localJadawelManyRowsServiceForm.limitHelper',
          this.$config.public.automationMaxRowsPerStep
        ),
      ].join(' ')
    },
  },
}
</script>
