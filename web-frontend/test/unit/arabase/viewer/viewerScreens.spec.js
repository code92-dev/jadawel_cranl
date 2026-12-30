import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'
import { createStore } from 'vuex'

import PageEmptyState from '@jadawel/modules/arabase/builder/components/PageEmptyState'
import KanbanView from '@jadawel/modules/arabase/kanban/components/KanbanView'
import HtmlPageView from '@jadawel/modules/arabase/views/components/HtmlPageView'
import AutomationHeader from '@jadawel/modules/automation/components/AutomationHeader'
import PageHeader from '@jadawel/modules/builder/components/page/header/PageHeader'
import TemplateHeader from '@jadawel/modules/core/components/template/TemplateHeader'
import TrashContents from '@jadawel/modules/core/components/trash/TrashContents'
import APIToken from '@jadawel/modules/database/components/settings/APIToken'
import APITokenSettings from '@jadawel/modules/database/components/settings/APITokenSettings'
import GridView from '@jadawel/modules/database/components/view/grid/GridView'
import { TestApp } from '@jadawel/test/helpers/testApp'
import { viewerHasPermission } from '@jadawel/test/unit/arabase/viewer/viewerPermissions'

const roles = [
  ['VIEWER', viewerHasPermission],
  ['MEMBER', () => true],
]

/** Each screen as a viewer and as a member, who must notice nothing. */
describe.each(roles)('Screens of a %s', (role, hasPermission) => {
  const isMember = role === 'MEMBER'
  const workspace = { id: 1, name: 'Sales', permissions: role }
  let testApp = null
  let global = null

  beforeEach(() => {
    testApp = new TestApp()
    testApp.store.commit('workspace/SET_ITEMS', [
      { ...workspace, _: { permissionsLoaded: true, loading: false } },
    ])
    global = { mocks: { $hasPermission: hasPermission } }
  })

  afterEach(() => testApp.afterEach())

  test('an automation shows its history, and buttons to those who may', () => {
    const store = createStore({
      getters: {
        'workspace/get': () => () => workspace,
        'automationWorkflow/getActiveSidePanel': () => null,
      },
    })
    const wrapper = mount(AutomationHeader, {
      props: { automation: { id: 2, workspace: { id: 1 } } },
      global: {
        plugins: [
          store,
          {
            install: (app) =>
              (app.$nuxt = {
                $hasPermission: hasPermission,
                $registry: { get: () => ({}) },
              }),
          },
        ],
        provide: {
          workflow: ref({ id: 3, state: 'draft', nodes: [] }),
          isDev: false,
        },
        mocks: { $t: (key) => key },
        directives: { tooltip: {} },
        stubs: {
          WorkflowSettingsModal: true,
          ClientOnly: true,
          Badge: { template: '<span><slot /></span>' },
          Button: { template: '<button><slot /></button>' },
          SwitchInput: { template: '<input class="switch" />' },
        },
      },
    })
    const find = (selector) => wrapper.find(selector).exists()
    expect(find('[data-item-type="history"]')).toBe(true)
    expect(wrapper.text()).toContain('automationHeader.switchLabelDraft')
    expect(find('[data-item-type="settings"]')).toBe(isMember)
    expect(find('.switch')).toBe(isMember)
    expect(find('[data-highlight="automation-test-run"]')).toBe(isMember)
    expect(find('[data-highlight="automation-publish"]')).toBe(isMember)
    expect(find('[data-test="read-only-badge"]')).toBe(!isMember)
    wrapper.unmount()
  })

  test('the page editor says that it is only for looking', async () => {
    const wrapper = await testApp.mount(PageHeader, {
      global: {
        ...global,
        provide: { workspace, builder: { id: 2 }, currentPage: { id: 3 } },
        stubs: {
          PageHeaderMenuItems: true,
          DeviceSelector: true,
          PageActions: true,
        },
      },
    })
    expect(wrapper.find('[data-test="read-only-badge"]').exists()).toBe(
      !isMember
    )
  })

  test('an empty page of an application', async () => {
    const wrapper = await testApp.mount(PageEmptyState, {
      props: { page: { id: 3, elements: [] } },
      global: {
        ...global,
        provide: { workspace, builder: { id: 2 }, currentPage: { id: 3 } },
      },
    })
    expect(wrapper.findAll('button').length > 0).toBe(isMember)
    expect(wrapper.text()).toContain(
      isMember ? 'pageEmpty.text' : 'pageEmpty.readOnly'
    )
  })

  test('the trash', async () => {
    const entry = {
      id: 1,
      trash_item_id: 5,
      trash_item_type: 'table',
      name: 'Orders',
      user_who_trashed: 'Sara',
      trashed_at: '2026-08-01T10:00:00Z',
    }
    const wrapper = await testApp.mount(TrashContents, {
      props: {
        // As the trash lists it: without a role.
        selectedTrashWorkspace: { id: 1, name: 'Sales', trashed: false },
        trashContents: [entry],
        loadingContents: false,
        loadingNextPage: false,
        totalServerSideTrashContentsCount: 1,
      },
      global,
    })
    expect(wrapper.findAll('.trash-entry')).toHaveLength(1)
    expect(wrapper.find('.trash-entry__action').exists()).toBe(isMember)
    const empty = wrapper.find('.trash__title-right button')
    expect(empty.element.style.display === 'none').toBe(!isMember)
  })

  test('a template is installed where something may be created', async () => {
    const wrapper = await testApp.mount(TemplateHeader, {
      props: { template: { id: 1, name: 'CRM', icon: '' }, category: null },
      global,
    })
    expect(wrapper.vm.workspaces).toHaveLength(isMember ? 1 : 0)
  })

  test('an API token', async () => {
    const token = {
      id: 4,
      name: 'Old',
      key: 'secret',
      workspace: 1,
      permissions: { create: true, read: true, update: false, delete: false },
    }
    const wrapper = await testApp.mount(APIToken, { props: { token }, global })
    const switches = wrapper.findAll('.api-token__permission .switch')
    expect(switches).toHaveLength(4)
    for (const item of switches) {
      expect(item.classes('switch--disabled')).toBe(!isMember)
    }
    await wrapper.find('.api-token__more').trigger('click')
    const menu = document.body.textContent
    expect(menu).toContain('action.delete')
    expect(menu.includes('action.rename')).toBe(isMember)
    expect(menu.includes('apiToken.generateNewToken')).toBe(isMember)
  })

  test('the list of API tokens', async () => {
    testApp.mock.onGet('/database/tokens/').reply(200, [])
    const wrapper = await testApp.mount(APITokenSettings, { global })
    await flushPromises()
    expect(wrapper.find('.button--primary').exists()).toBe(isMember)
  })

  test('a board without a grouping field', async () => {
    testApp.mock.onGet(/kanban/).reply(200, { stacks: [], field_options: {} })
    const wrapper = await testApp.mount(KanbanView, {
      props: {
        database: { id: 1, workspace },
        table: { id: 2 },
        view: { id: 3, single_select_field: null, decorations: [] },
        fields: [],
        readOnly: false,
        storePrefix: 'page/',
      },
      global,
    })
    await flushPromises()
    expect(wrapper.find('.dropdown').exists()).toBe(isMember)
    expect(wrapper.text()).toContain(
      isMember ? 'kanbanView.chooseGroupingField' : 'kanbanView.noGroupingField'
    )
  })

  test('an empty HTML page', async () => {
    const wrapper = await testApp.mount(HtmlPageView, {
      props: {
        database: { id: 1, workspace },
        table: { id: 2 },
        view: { id: 3, name: 'Page', html: '' },
        fields: [],
        readOnly: false,
        storePrefix: 'page/',
      },
      global: {
        mocks: global.mocks,
        stubs: { HtmlPageOnboarding: true, McpArtifactApprovalPanel: true },
      },
    })
    await flushPromises()
    expect(wrapper.find('html-page-onboarding-stub').exists()).toBe(isMember)
    expect(wrapper.text().includes('htmlPageView.emptyTitle')).toBe(!isMember)
  })

  test('the delete key on selected cells', async () => {
    const dispatch = vi.fn()
    const component = {
      readOnly: false,
      storePrefix: 'page/',
      table: { id: 2 },
      view: { id: 3 },
      database: { workspace },
      $hasPermission: hasPermission,
      $store: { dispatch },
    }
    component.canUpdateRows = GridView.methods.canUpdateRows.bind(component)
    await GridView.methods.clearValuesFromMultipleCellSelection.call(component)
    expect(dispatch.mock.calls.length > 0).toBe(isMember)
  })
})
