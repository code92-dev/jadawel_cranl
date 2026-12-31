<template>
  <form @submit.prevent @keydown.enter.prevent>
    <FormGroup
      small-label
      required
      class="margin-bottom-2"
      :label="$t('startWorkflowNodeForm.workflowLabel')"
      :helper-text="workflowHelper"
      :error-message="
        values.workflow_id && !target
          ? $t('nodeType.startWorkflowNotFound')
          : ''
      "
    >
      <Dropdown v-model="values.workflow_id" fixed-items>
        <DropdownSection
          v-for="automation in automations"
          :key="automation.id"
          :title="automation.name"
        >
          <DropdownItem
            v-for="workflow in automation.workflows"
            :key="workflow.id"
            :name="workflow.name"
            :value="workflow.id"
            indented
          />
        </DropdownSection>
      </Dropdown>
    </FormGroup>
    <Alert v-if="problem" type="warning">
      <p>{{ problem }}</p>
    </Alert>
    <FormGroup
      v-if="takesPayload"
      small-label
      :label="$t('startWorkflowNodeForm.payloadLabel')"
      :helper-text="$t('startWorkflowNodeForm.payloadHelper')"
    >
      <InjectedFormulaInput v-model="values.payload" />
    </FormGroup>
  </form>
</template>

<script>
import { counted } from '@jadawel/modules/core/utils/plural'
import form from '@jadawel/modules/core/mixins/form'
import InjectedFormulaInput from '@jadawel/modules/core/components/formula/InjectedFormulaInput'
import { WORKFLOW_STATES } from '@jadawel/modules/automation/components/enums'
import AutomationWorkflowNodeService from '@jadawel/modules/automation/services/automationWorkflowNode'

/**
 * The settings of the step that starts another workflow. It belongs to the node and not
 * to its service, because only an automation knows the other workflows.
 */
export default {
  name: 'StartWorkflowNodeForm',
  components: { InjectedFormulaInput },
  mixins: [form],
  inject: ['applicationContext'],
  data() {
    return {
      allowedValues: ['workflow_id', 'payload'],
      values: { workflow_id: null, payload: {} },
      // The type of the event a workflow that isn't live starts with, once it's known.
      draftTriggerType: null,
    }
  },
  computed: {
    workflowHelper() {
      return counted(
        this,
        'startWorkflowNodeForm.workflowHelper',
        this.$config.public.automationMaxChainLength
      )
    },
    nodeType() {
      return this.$registry.get('node', this.applicationContext.node.type)
    },
    automations() {
      return this.nodeType
        .getAutomations(this.applicationContext.automation)
        .map((other) => ({
          id: other.id,
          name: other.name,
          workflows:
            this.$store.getters['automationWorkflow/getOrderedWorkflows'](
              other
            ),
        }))
        .filter(({ workflows }) => workflows.length)
    },
    target() {
      return this.automations
        .flatMap(({ workflows }) => workflows)
        .find(({ id }) => id === this.values.workflow_id)
    },
    isTargetLive() {
      return this.target?.state === WORKFLOW_STATES.LIVE
    },
    triggerType() {
      // What was changed since the last publication doesn't run.
      return this.isTargetLive
        ? this.target.published_trigger_type
        : this.draftTriggerType
    },
    takesPayload() {
      // Also shown while the type isn't known.
      return (
        Boolean(this.target) &&
        (!this.triggerType || this.triggerType === 'http_trigger')
      )
    },
    /** Why the chosen workflow can't be started as it is now. */
    problem() {
      return this.target
        ? this.nodeType.getStartProblem(this.target, this.triggerType)
        : ''
    },
  },
  watch: {
    // It was changed by an undo or somebody else.
    'defaultValues.workflow_id'(workflowId) {
      this.values.workflow_id = workflowId
    },
    'values.workflow_id': {
      handler: 'fetchDraftTriggerType',
      immediate: true,
    },
  },
  methods: {
    async fetchDraftTriggerType(workflowId) {
      this.draftTriggerType = null
      if (!workflowId || this.isTargetLive) {
        return
      }
      try {
        const { data } = await AutomationWorkflowNodeService(this.$client).get(
          workflowId
        )
        if (workflowId === this.values.workflow_id) {
          this.draftTriggerType =
            data.map(({ type }) => type).find((type) => this.isTrigger(type)) ||
            'none'
        }
      } catch (error) {
        // Only the hints need it: the run says why a workflow can't be started.
      }
    },
    isTrigger(type) {
      return (
        this.$registry.exists('node', type) &&
        this.$registry.get('node', type).isTrigger
      )
    },
  },
}
</script>
