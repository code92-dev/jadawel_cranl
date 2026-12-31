<template>
  <div>
    <SidebarApplication
      ref="sidebarApplication"
      :workspace="workspace"
      :application="application"
      @selected="selected"
    >
      <template #body>
        <client-only>
          <template v-if="isAppSelected(application)">
            <!-- Jadawel fork: first, because it moves itself to the body. Vue can't put
            a link that comes back with another role in front of it. -->
            <CreateAutomationWorkflowModal
              ref="createAutomationWorkflowModal"
              :automation="application"
              :workspace="application.workspace"
            ></CreateAutomationWorkflowModal>
            <ul class="tree__subs">
              <SidebarItemAutomation
                v-for="workflow in orderedWorkflows"
                :key="workflow.id"
                v-sortable="{
                  id: workflow.id,
                  update: orderWorkflows,
                  marginTop: -1.5,
                  enabled: $hasPermission(
                    'automation.order_workflows',
                    application,
                    application.workspace.id
                  ),
                }"
                :automation="application"
                :workflow="workflow"
              ></SidebarItemAutomation>
            </ul>

            <a
              v-if="
                $hasPermission(
                  'automation.create_workflow',
                  application,
                  application.workspace.id
                )
              "
              class="tree__sub-add"
              @click="$refs.createAutomationWorkflowModal.show()"
            >
              <i class="tree__sub-add-icon iconoir-plus"></i>
              {{ $t('sidebarComponentAutomation.createAutomationWorkflow') }}
            </a>
          </template>
        </client-only>
      </template>
    </SidebarApplication>
  </div>
</template>

<script>
import SidebarApplication from '@jadawel/modules/core/components/sidebar/SidebarApplication'
import SidebarItemAutomation from '@jadawel/modules/automation/components/sidebar/SidebarItemAutomation'
import CreateAutomationWorkflowModal from '@jadawel/modules/automation/components/workflow/CreateAutomationWorkflowModal'

import { mapGetters } from 'vuex'
import { notifyIf } from '@jadawel/modules/core/utils/error'

export default {
  name: 'SidebarComponentAutomation',
  components: {
    SidebarApplication,
    SidebarItemAutomation,
    CreateAutomationWorkflowModal,
  },
  props: {
    application: {
      type: Object,
      required: true,
    },
    workspace: {
      type: Object,
      required: true,
    },
  },
  computed: {
    ...mapGetters({
      isAppSelected: 'application/isSelected',
      getOrderedWorkflows: 'automationWorkflow/getOrderedWorkflows',
    }),
    orderedWorkflows() {
      return this.getOrderedWorkflows(this.application)
    },
  },
  methods: {
    selected(application) {
      try {
        this.$store.dispatch('application/select', application)
      } catch (error) {
        if (error.name !== 'NavigationDuplicated') {
          notifyIf(error, 'workspace')
        }
      }
    },
    orderWorkflows(order, oldOrder) {
      try {
        this.$store.dispatch('automationWorkflow/order', {
          automation: this.application,
          order,
          oldOrder,
        })
      } catch (error) {
        notifyIf(error, 'automationWorkflow')
      }
    },
  },
}
</script>
