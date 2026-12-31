<template>
  <form @submit.prevent @keydown.enter.prevent>
    <FormGroup
      small-label
      required
      class="margin-bottom-2"
      :label="$t('gotoNodeForm.destinationLabel')"
      :helper-text="destinationHelper"
      :error-message="
        isDestinationInvalid ? $t('nodeType.gotoDestinationInvalid') : ''
      "
    >
      <p v-if="!destinations.length">
        {{ $t('gotoNodeForm.destinationEmpty') }}
      </p>
      <Dropdown v-else v-model="values.destination_service_id">
        <DropdownItem
          v-for="destination in destinations"
          :key="destination.serviceId"
          :name="destination.label"
          :value="destination.serviceId"
          :icon="destination.icon"
        />
      </Dropdown>
    </FormGroup>
    <FormGroup
      small-label
      :label="$t('gotoNodeForm.conditionLabel')"
      :helper-text="$t('gotoNodeForm.conditionHelper')"
    >
      <InjectedFormulaInput
        v-model="condition"
        :enabled-modes="['advanced']"
        :placeholder="CONDITION_EXAMPLE"
      />
    </FormGroup>
  </form>
</template>

<script>
import { counted } from '@jadawel/modules/core/utils/plural'
import form from '@jadawel/modules/core/mixins/form'
import InjectedFormulaInput from '@jadawel/modules/core/components/formula/InjectedFormulaInput'

// The same in every language.
const CONDITION_EXAMPLE = "get('previous_node.1.status') = 'pending'"

/**
 * The settings of the step that goes back to an earlier one. It belongs to the node and
 * not to its service, because only the node knows the other steps.
 */
export default {
  name: 'GotoNodeForm',
  components: { InjectedFormulaInput },
  mixins: [form],
  inject: ['applicationContext'],
  data() {
    return {
      allowedValues: ['condition', 'destination_service_id'],
      values: { condition: {}, destination_service_id: null },
    }
  },
  computed: {
    CONDITION_EXAMPLE: () => CONDITION_EXAMPLE,
    destinationHelper() {
      return counted(
        this,
        'gotoNodeForm.destinationHelper',
        this.$config.public.automationMaxJumpsPerRun
      )
    },
    destinations() {
      const { node, workflow, automation } = this.applicationContext
      return this.$registry
        .get('node', node.type)
        .getDestinations({ node, workflow })
        .map((destination) => {
          const nodeType = this.$registry.get('node', destination.type)
          return {
            serviceId: destination.service.id,
            label: nodeType.getLabel({ automation, node: destination }),
            icon: nodeType.iconClass,
          }
        })
    },
    isDestinationInvalid() {
      const chosen = this.values.destination_service_id
      return Boolean(
        chosen &&
        !this.destinations.some(({ serviceId }) => serviceId === chosen)
      )
    },
    condition: {
      // The simple mode turns what is typed into a text, and any text counts as true.
      get() {
        const { condition } = this.values
        return {
          ...condition,
          mode: condition?.formula ? condition.mode : 'advanced',
        }
      },
      set(condition) {
        this.values.condition = condition
      },
    },
  },
  watch: {
    // The destination was replaced by another step, or it was changed by an undo or
    // somebody else.
    'defaultValues.destination_service_id'(serviceId) {
      this.values.destination_service_id = serviceId
    },
  },
}
</script>
