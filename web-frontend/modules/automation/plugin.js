import { defineNuxtPlugin } from '#app'
import {
  GeneralAutomationSettingsType,
  IntegrationsAutomationSettingsType,
} from '@jadawel/modules/automation/automationSettingTypes'

import { AutomationApplicationType } from '@jadawel/modules/automation/applicationTypes'
import { AutomationWorkflowLastViewedItemType } from '@jadawel/modules/automation/lastViewedItemTypes'
import automationApplicationStore from '@jadawel/modules/automation/store/automationApplication'
import automationWorkflowStore from '@jadawel/modules/automation/store/automationWorkflow'
import automationWorkflowNodeStore from '@jadawel/modules/automation/store/automationWorkflowNode'
import automationHistoryStore from '@jadawel/modules/automation/store/automationHistory'
import {
  LocalJadawelCreateRowActionNodeType,
  LocalJadawelUpdateRowActionNodeType,
  LocalJadawelCreateRowsActionNodeType,
  LocalJadawelUpdateRowsActionNodeType,
  LocalJadawelDeleteRowActionNodeType,
  LocalJadawelGetRowActionNodeType,
  LocalJadawelListRowsActionNodeType,
  LocalJadawelRowsCreatedTriggerNodeType,
  LocalJadawelRowsUpdatedTriggerNodeType,
  LocalJadawelRowsDeletedTriggerNodeType,
  CoreHTTPTriggerNodeType,
  CoreInboundEmailTriggerNodeType,
  LocalJadawelAggregateRowsActionNodeType,
  CoreHttpRequestNodeType,
  CoreIteratorNodeType,
  CoreWaitNodeType,
  CoreGotoNodeType,
  CoreStartWorkflowNodeType,
  CoreSMTPEmailNodeType,
  CoreRouterNodeType,
  CorePeriodicTriggerNodeType,
  CoreResponseNodeType,
  AIAgentActionNodeType,
  SlackWriteMessageNodeType,
} from '@jadawel/modules/automation/nodeTypes'
import {
  DuplicateAutomationWorkflowJobType,
  PublishAutomationWorkflowJobType,
} from '@jadawel/modules/automation/jobTypes'
import { WorkflowDisabledNotificationType } from '@jadawel/modules/automation/notificationTypes.jsx'
import {
  HistoryEditorSidePanelType,
  NodeEditorSidePanelType,
} from '@jadawel/modules/automation/editorSidePanelTypes'
import { AutomationSearchType } from '@jadawel/modules/automation/searchTypes'
import { searchTypeRegistry } from '@jadawel/modules/core/search/types/registry'
import { AutomationGuidedTourType } from '@jadawel/modules/automation/guidedTourTypes'
import {
  PreviousNodeDataProviderType,
  CurrentIterationDataProviderType,
  CurrentNodeDataProviderType,
} from '@jadawel/modules/automation/dataProviderTypes'

export default defineNuxtPlugin({
  name: 'automation',
  dependsOn: ['core', 'store'],
  setup(nuxtApp) {
    const { $registry, $store } = nuxtApp

    const context = { app: nuxtApp }

    // Register stores
    $store.registerModuleNuxtSafe(
      'automationApplication',
      automationApplicationStore
    )
    $store.registerModuleNuxtSafe('automationWorkflow', automationWorkflowStore)
    $store.registerModuleNuxtSafe(
      'automationWorkflowNode',
      automationWorkflowNodeStore
    )
    $store.registerModuleNuxtSafe('automationHistory', automationHistoryStore)
    $store.registerModuleNuxtSafe(
      'template/automationApplication',
      automationApplicationStore
    )

    $registry.registerNamespace('automationDataProvider')
    $registry.registerNamespace('node')
    $registry.registerNamespace('editorSidePanel')

    // Automation data providers
    $registry.register('application', new AutomationApplicationType(context))
    $registry.register(
      'lastViewedItem',
      new AutomationWorkflowLastViewedItemType(context)
    )
    $registry.register(
      'automationDataProvider',
      new PreviousNodeDataProviderType(context)
    )
    $registry.register(
      'automationDataProvider',
      new CurrentIterationDataProviderType(context)
    )
    $registry.register(
      'automationDataProvider',
      new CurrentNodeDataProviderType(context)
    )

    // Automation node types
    $registry.register(
      'node',
      new LocalJadawelRowsCreatedTriggerNodeType(context)
    )
    $registry.register(
      'node',
      new LocalJadawelRowsUpdatedTriggerNodeType(context)
    )
    $registry.register(
      'node',
      new LocalJadawelRowsDeletedTriggerNodeType(context)
    )
    $registry.register('node', new CoreHTTPTriggerNodeType(context))
    $registry.register('node', new CoreInboundEmailTriggerNodeType(context))
    $registry.register('node', new LocalJadawelCreateRowActionNodeType(context))
    $registry.register('node', new LocalJadawelUpdateRowActionNodeType(context))
    $registry.register('node', new CoreHttpRequestNodeType(context))
    $registry.register('node', new CoreSMTPEmailNodeType(context))
    $registry.register('node', new CoreRouterNodeType(context))
    $registry.register('node', new CoreResponseNodeType(context))
    $registry.register('node', new CoreIteratorNodeType(context))
    $registry.register('node', new CoreWaitNodeType(context))
    $registry.register('node', new CoreGotoNodeType(context))
    $registry.register('node', new CoreStartWorkflowNodeType(context))
    $registry.register('node', new SlackWriteMessageNodeType(context))
    $registry.register(
      'node',
      new LocalJadawelCreateRowsActionNodeType(context)
    )
    $registry.register(
      'node',
      new LocalJadawelUpdateRowsActionNodeType(context)
    )
    $registry.register('node', new LocalJadawelDeleteRowActionNodeType(context))
    $registry.register('node', new LocalJadawelGetRowActionNodeType(context))
    $registry.register('node', new LocalJadawelListRowsActionNodeType(context))
    $registry.register(
      'node',
      new LocalJadawelAggregateRowsActionNodeType(context)
    )
    $registry.register('node', new CorePeriodicTriggerNodeType(context))
    $registry.register('node', new AIAgentActionNodeType(context))

    // Automation job types
    $registry.register('job', new DuplicateAutomationWorkflowJobType(context))
    $registry.register('job', new PublishAutomationWorkflowJobType(context))
    $registry.register(
      'notification',
      new WorkflowDisabledNotificationType(context)
    )

    // Automation settings
    $registry.registerNamespace('automationSettings')
    $registry.register(
      'automationSettings',
      new GeneralAutomationSettingsType(context)
    )
    $registry.register(
      'automationSettings',
      new IntegrationsAutomationSettingsType(context)
    )

    // Automation editor side panels
    $registry.register('editorSidePanel', new NodeEditorSidePanelType(context))
    $registry.register(
      'editorSidePanel',
      new HistoryEditorSidePanelType(context)
    )

    // Automation search type
    searchTypeRegistry.register(new AutomationSearchType(context))

    // Automation guided tour
    $registry.register('guidedTour', new AutomationGuidedTourType(context))
  },
})
