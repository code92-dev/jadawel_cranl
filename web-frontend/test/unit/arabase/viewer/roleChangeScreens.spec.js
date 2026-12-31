import { flushPromises } from '@vue/test-utils'
import { ref } from 'vue'

import AutomationWorkflowContent from '@jadawel/modules/automation/components/AutomationWorkflowContent'
import SidebarComponentAutomation from '@jadawel/modules/automation/components/sidebar/SidebarComponentAutomation'
import SidebarComponentBuilder from '@jadawel/modules/builder/components/sidebar/SidebarComponentBuilder'
import Sidebar from '@jadawel/modules/database/components/sidebar/Sidebar'
import { TestApp } from '@jadawel/test/helpers/testApp'
import { viewerHasPermission } from '@jadawel/test/unit/arabase/viewer/viewerPermissions'

/**
 * What is open takes over a new role at once. A menu or a window moves itself to
 * the end of the page, so an element that comes back can't be placed before it.
 */
describe('What is open while the role of the person changes', () => {
  let testApp = null
  let errors = null
  let workspace = null
  const role = ref('MEMBER')
  const hasPermission = (operation) =>
    role.value === 'MEMBER' || viewerHasPermission(operation)

  beforeEach(async () => {
    testApp = new TestApp()
    errors = []
    role.value = 'MEMBER'
    await testApp.store.dispatch('workspace/forceCreate', {
      id: 1,
      name: 'W',
      order: 1,
      permissions: 'MEMBER',
      users: [],
    })
    workspace = testApp.store.getters['workspace/get'](1)
  })
  afterEach(() => testApp.afterEach())

  const mount = (component, props) => {
    const nuxtApp = useNuxtApp()
    return testApp.mount(component, {
      props,
      global: {
        plugins: [
          {
            install(app) {
              app.config.errorHandler = (error) => errors.push(error.message)
              app.$nuxt = new Proxy(nuxtApp, {
                get: (target, key) =>
                  key === '$hasPermission' ? hasPermission : target[key],
              })
            },
          },
        ],
        mocks: { $hasPermission: hasPermission },
      },
    })
  }

  /** From member to viewer and back; returns what `look` finds with each role. */
  const changeRole = async (look) => {
    const found = []
    for (const next of ['VIEWER', 'MEMBER', 'VIEWER', 'MEMBER']) {
      role.value = next
      await flushPromises()
      workspace.permissions = next
      await flushPromises()
      found.push(look())
    }
    return found
  }

  test.each([
    ['automation', SidebarComponentAutomation, { workflows: [] }],
    ['builder', SidebarComponentBuilder, { pages: [] }],
    ['database', Sidebar, { tables: [] }],
  ])('the %s in the sidebar', async (type, component, values) => {
    const { store } = testApp
    await store.dispatch('application/forceCreate', {
      id: 2,
      type,
      name: 'A',
      order: 1,
      workspace: { id: 1 },
      integrations: [],
      user_sources: [],
      ...values,
    })
    const application = store.getters['application/get'](2)
    store.commit('application/SET_SELECTED', application)
    const wrapper = await mount(component, { application, workspace })
    const add = () => wrapper.find('.tree__sub-add').exists()
    expect(add()).toBe(true)

    const found = await changeRole(add)
    expect(errors).toEqual([])
    expect(found).toEqual([false, true, false, true])
  })

  test.each([null, 1, 2])(
    'the automation page, with step %s open',
    async (selected) => {
      const node = (id, type, service) => ({
        id,
        type,
        service: { id, type, ...service },
        workflow: 3,
        _: { loading: false, selected: false },
      })
      const nodes = [
        node(1, 'local_jadawel_rows_created', { table_id: 1 }),
        node(2, 'smtp_email', {}),
      ]
      const workflow = {
        id: 3,
        state: 'live',
        published_on: '2026-12-30T10:00:00Z',
        graph: { 0: 1, 1: { next: { '': [2] } }, 2: {} },
        nodes,
        nodeMap: { 1: nodes[0], 2: nodes[1] },
        selectedNodeId: selected,
        selectedNode: nodes.find(({ id }) => id === selected) || null,
        _: { loading: false, selected: true },
      }
      const automation = {
        id: 2,
        type: 'automation',
        workspace: { id: 1 },
        workflows: [workflow],
        integrations: [],
        _: {},
      }
      testApp.store.commit(
        'automationWorkflow/SET_ACTIVE_SIDE_PANEL',
        selected ? 'node' : null
      )
      const wrapper = await mount(AutomationWorkflowContent, {
        workspace,
        automation,
        workflow,
      })
      const menus = () =>
        wrapper.findAll('.workflow-node-content__more--wrapper').length
      expect(menus()).toBe(2)

      const found = await changeRole(menus)
      expect(errors).toEqual([])
      expect(found).toEqual([0, 2, 0, 2])
    }
  )
})
