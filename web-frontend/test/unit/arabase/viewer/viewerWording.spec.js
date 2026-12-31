import { mockNuxtImport } from '@nuxt/test-utils/runtime'

import moment from '@jadawel/modules/core/moment'
import { TestApp } from '@jadawel/test/helpers/testApp'
import AllWorkspacesWorkspaceBox from '@jadawel/modules/core/components/allWorkspaces/AllWorkspacesWorkspaceBox'
import DefaultErrorPage from '@jadawel/modules/core/components/DefaultErrorPage'
import FileUploaded from '@jadawel/modules/core/components/files/FileUploaded'
import SettingsPage from '@jadawel/modules/core/pages/settings'
import ReadOnlyForm from '@jadawel/modules/core/components/ReadOnlyForm'
import WorkflowEdge from '@jadawel/modules/automation/components/workflow/WorkflowEdge'
import { MembersWorkspaceSettingsPageType } from '@jadawel/modules/core/workspaceSettingsPageTypes'
import { DatabaseRowSearchType } from '@jadawel/modules/database/searchTypes'
import { formatDateSeparator } from '@jadawel/modules/database/utils/date'
import { viewerHasPermission } from '@jadawel/test/unit/arabase/viewer/viewerPermissions'

mockNuxtImport('useRoute', () => () => ({
  name: 'settings-members',
  params: { workspaceId: '1' },
}))

/** What somebody who only looks is offered and told, and in which words. */
describe('What a viewer reads', () => {
  let testApp = null
  const t = (key, values) => (values ? `${key} ${JSON.stringify(values)}` : key)

  beforeEach(() => {
    testApp = new TestApp()
    testApp.authenticate({ id: 1, preferences: {} })
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  test.each([
    ['ADMIN', ['allWorkspaces.create', 'allWorkspaces.members']],
    ['MEMBER', ['allWorkspaces.create']],
    ['VIEWER', []],
    ['GUEST', []],
  ])('the home card offers a %s only what works', async (role, expected) => {
    await testApp.store.dispatch('workspace/forceCreate', {
      id: 1,
      name: 'Acme',
      users: [],
      permissions: role,
    })
    const wrapper = await testApp.mount(AllWorkspacesWorkspaceBox, {
      props: {
        workspace: testApp.store.getters['workspace/get'](1),
        applications: [],
        totalApplicationCount: 0,
      },
    })
    const actions = wrapper
      .findAll('.workspace-box__actions .workspace-box__action')
      .map((button) => button.text())
      .filter(Boolean)
    expect(actions).toEqual(expected)
    expect(wrapper.get('.workspace-box__empty').text()).toBe(
      ['allWorkspaces.noApplications', ...expected.slice(0, 1)].join('')
    )
  })

  test('the members page is not for a viewer', () => {
    const page = (can) =>
      new MembersWorkspaceSettingsPageType({ app: { $hasPermission: can } })
    expect(page(viewerHasPermission).hasPermission({ id: 1 })).toBe(false)
    expect(page(() => true).hasPermission({ id: 1 })).toBe(true)
  })

  test.each([
    [true, null],
    [false, 403],
  ])('the address of a settings page asks for the right', async (may, code) => {
    await testApp.store.dispatch('workspace/forceCreate', {
      id: 1,
      name: 'Acme',
      users: [],
    })
    testApp.mock.onGet('/workspaces/1/permissions/').reply(200, [])
    const type = testApp.getRegistry().get('workspaceSettingsPage', 'members')
    vi.spyOn(type, 'hasPermission').mockReturnValue(may)

    let refused = null
    try {
      await testApp.mount(SettingsPage, {
        global: { stubs: { NuxtPage: true } },
      })
    } catch (error) {
      refused = error.statusCode
    }
    expect(refused).toBe(code)
  })

  test.each([true, false])(
    'the canvas hides its plus: %s',
    async (readOnly) => {
      const node = { id: 1, type: 'create_row', workflow: 1 }
      const wrapper = await testApp.mount(WorkflowEdge, {
        props: { node, readOnly },
        global: {
          provide: { workflow: { value: { id: 1, graph: {}, nodeMap: {} } } },
          stubs: { WorkflowAddBtnNode: true },
        },
      })
      const plus = wrapper.get('.workflow-edge__add-button')
      expect(plus.attributes('style') || '').toBe(
        readOnly ? 'visibility: hidden;' : ''
      )
      expect(
        wrapper.find('.workflow-edge__dropzone-wrapper--read-only').exists()
      ).toBe(readOnly)
    }
  )

  test('a refusal is not called a failure', async () => {
    const text = async (statusCode) => {
      const wrapper = await testApp.mount(DefaultErrorPage, {
        props: { error: { statusCode, message: 'No' } },
      })
      return wrapper.get('.placeholder__content').text()
    }
    expect(await text(403)).toBe('errorLayout.notAllowed')
    expect(await text(500)).toBe('errorLayout.error')
  })

  test('a day in the history is called by its translated name', () => {
    expect(formatDateSeparator(t, moment.utc())).toBe('datetime.today')
    expect(formatDateSeparator(t, moment.utc().subtract(1, 'day'))).toBe(
      'datetime.yesterday'
    )
  })

  test('the date of a file is put together by the translation', async () => {
    const wrapper = await testApp.mount(FileUploaded, {
      props: {
        file: {
          visible_name: 'a.txt',
          url: 'https://files.example/a.txt',
          uploaded_at: '2026-12-30T15:33:00Z',
          size: 1,
        },
      },
    })
    expect(wrapper.get('.field-file__info').text()).toContain(
      'datetime.dateAtTime'
    )
    expect(wrapper.text()).not.toContain(' at ')
  })

  test('a found row is described in the language of the reader', () => {
    const type = new DatabaseRowSearchType({ app: { $i18n: { t } } })
    const metadata = {
      database_id: 1,
      table_id: 2,
      row_id: 3,
      database_name: 'Sales',
      table_name: 'Orders',
      primary_field_value: null,
    }
    const result = { title: 'Row #3', subtitle: 'Row in Sales / Orders' }
    expect(type.formatResultDisplay({ ...result, metadata })).toMatchObject({
      title: 'workspaceSearch.rowTitle {"id":3}',
      subtitle: 'workspaceSearch.rowIn {"location":"Sales / Orders"}',
    })
    metadata.primary_field_value = 'First'
    expect(type.formatResultDisplay({ ...result, metadata }).title).toBe(
      'First'
    )
  })

  test('a form that is only read says so to a screen reader', async () => {
    const state = async (readOnly) =>
      (await testApp.mount(ReadOnlyForm, { props: { readOnly } })).attributes(
        'aria-disabled'
      )
    expect(await state(true)).toBe('true')
    expect(await state(false)).toBeUndefined()
  })
})
