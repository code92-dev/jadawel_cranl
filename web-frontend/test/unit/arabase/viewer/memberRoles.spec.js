import flushPromises from 'flush-promises'

import { TestApp } from '@jadawel/test/helpers/testApp'
import MembersTable from '@jadawel/modules/core/components/settings/members/MembersTable'
import MembersInvitesTable from '@jadawel/modules/core/components/settings/members/MembersInvitesTable'
import arRaw from '@jadawel/modules/core/locales/ar.json?raw'
import enRaw from '@jadawel/modules/core/locales/en.json?raw'
import { countedBy } from '@jadawel/modules/core/utils/plural'

/** The owner gives and takes the viewer role in the settings of the workspace. */
describe('The role of a member in the workspace settings', () => {
  let testApp = null
  let workspace = null

  const user = (id, permissions) => ({
    id: id * 10,
    user_id: id,
    name: `Person ${id}`,
    email: `person-${id}@example.com`,
    two_factor_auth: { is_enabled: false },
    permissions,
  })

  beforeEach(async () => {
    testApp = new TestApp()
    testApp.authenticate({ id: 1, first_name: 'Owner', preferences: {} })
    await testApp.store.dispatch('workspace/forceCreate', {
      id: 1,
      name: 'Acme',
      order: 1,
      permissions: 'ADMIN',
      users: [user(1, 'ADMIN'), user(2, 'MEMBER')],
    })
    workspace = testApp.store.getters['workspace/get'](1)
    await testApp.store.dispatch('workspace/forceRefreshRoles', workspace)
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  const mount = async (component, url, rows) => {
    testApp.mock.onGet(url).reply(200, rows)
    const wrapper = await testApp.mount(component, { props: { workspace } })
    await flushPromises()
    return wrapper
  }

  const roles = (wrapper) =>
    wrapper
      .findAll('.data-table__table-cell--permissions')
      .map((cell) => cell.text())

  const choose = async (wrapper, row, name) => {
    await wrapper
      .findAll('.data-table__table-cell--permissions')
      [row].get('.member-role-field__link')
      .trigger('click')
    await flushPromises()
    const titles = [
      ...document.body.querySelectorAll('.context__menu-item-title'),
    ]
    titles.find((title) => title.textContent.trim() === name).click()
    await flushPromises()
  }

  test('changes to viewer and back', async () => {
    const wrapper = await mount(
      MembersTable,
      '/workspaces/users/workspace/1/',
      [user(1, 'ADMIN'), user(2, 'MEMBER')]
    )
    testApp.mock.onPatch('/workspaces/users/20/').reply(200, {})

    await choose(wrapper, 1, 'roles.viewer.name')
    expect(roles(wrapper)[1]).toBe('roles.viewer.name')

    await choose(wrapper, 1, 'permission.member')
    expect(roles(wrapper)[1]).toBe('permission.member')

    expect(testApp.mock.history.patch.map(({ data }) => data)).toEqual([
      '{"permissions":"VIEWER"}',
      '{"permissions":"MEMBER"}',
    ])
    expect(workspace.users[1].permissions).toBe('MEMBER')
  })

  test('changes for an invitation that is still open', async () => {
    const invitation = {
      id: 7,
      email: 'new@example.com',
      permissions: 'VIEWER',
    }
    const wrapper = await mount(
      MembersInvitesTable,
      '/workspaces/invitations/workspace/1/',
      [invitation]
    )
    expect(roles(wrapper)).toEqual(['roles.viewer.name'])
    testApp.mock.onPatch('/workspaces/invitations/7/').reply(200, {})

    await choose(wrapper, 0, 'permission.member')
    await choose(wrapper, 0, 'roles.viewer.name')

    expect(testApp.mock.history.patch.map(({ data }) => data)).toEqual([
      '{"permissions":"MEMBER"}',
      '{"permissions":"VIEWER"}',
    ])
    expect(roles(wrapper)).toEqual(['roles.viewer.name'])
  })

  const dialog = () =>
    [...document.body.querySelectorAll('.modal__box')].find((box) =>
      box.textContent.includes('guestRoleChangeModal.title')
    )
  const click = async (selector) => {
    dialog().querySelector(selector).click()
    // A window closes in the next task.
    await new Promise((resolve) => setTimeout(resolve))
    await flushPromises()
  }

  test('opens the workspace to a guest only after asking', async () => {
    const wrapper = await mount(
      MembersTable,
      '/workspaces/users/workspace/1/',
      [user(1, 'ADMIN'), user(2, 'GUEST')]
    )
    testApp.mock.onPatch('/workspaces/users/20/').reply(200, {})

    await choose(wrapper, 1, 'roles.viewer.name')
    expect(dialog().textContent).toContain('guestRoleChangeModal.access')
    expect(roles(wrapper)[1]).toBe('roles.guest.name')
    await click('.action__links a')
    expect(dialog()).toBe(undefined)
    expect(testApp.mock.history.patch).toHaveLength(0)
    expect(roles(wrapper)[1]).toBe('roles.guest.name')

    await choose(wrapper, 1, 'permission.member')
    expect(testApp.mock.history.patch).toHaveLength(0)
    await click('.button')
    expect(testApp.mock.history.patch.map(({ data }) => data)).toEqual([
      '{"permissions":"MEMBER"}',
    ])
    expect(roles(wrapper)[1]).toBe('permission.member')

    // Not a guest any more, so there is nothing to ask.
    await choose(wrapper, 1, 'roles.viewer.name')
    expect(testApp.mock.history.patch).toHaveLength(2)
  })

  test('asks for an open invitation of a guest too', async () => {
    const wrapper = await mount(
      MembersInvitesTable,
      '/workspaces/invitations/workspace/1/',
      [{ id: 7, email: 'new@example.com', permissions: 'GUEST' }]
    )
    testApp.mock.onPatch('/workspaces/invitations/7/').reply(200, {})

    await choose(wrapper, 0, 'permission.member')
    expect(testApp.mock.history.patch).toHaveLength(0)
    await click('.button')
    expect(testApp.mock.history.patch).toHaveLength(1)
    expect(roles(wrapper)).toEqual(['permission.member'])
  })

  test('the title counts the members and the invitations', () => {
    const title = (locale, raw, table, count) => {
      const at = (key) =>
        key.split('.').reduce((part, name) => part?.[name], JSON.parse(raw))
      const i18n = {
        locale,
        te: (key) => typeof at(key) === 'string',
        t: (key, values) =>
          at(key).replace(/{(\w+)}/g, (_, name) => values[name]),
      }
      return countedBy(i18n, `membersSettings.${table}.title`, count, {
        workspaceName: 'Acme',
      })
    }
    const ar = (table) =>
      [1, 2, 6, 11, 100].map((count) => title('ar', arRaw, table, count))
    const en = (table) =>
      [0, 1, 6].map((count) => title('en', enRaw, table, count))

    expect(ar('membersTable')).toEqual([
      'عضو واحد في Acme',
      'عضوان في Acme',
      '6 أعضاء في Acme',
      '11 عضوًا في Acme',
      '100 عضو في Acme',
    ])
    expect(ar('invitesTable')).toEqual([
      'دعوة معلّقة واحدة في Acme',
      'دعوتان معلّقتان في Acme',
      '6 دعوات معلّقة في Acme',
      '11 دعوة معلّقة في Acme',
      '100 دعوة معلّقة في Acme',
    ])
    expect(en('membersTable')).toEqual([
      'No members in Acme',
      '1 member in Acme',
      '6 members in Acme',
    ])
    expect(en('invitesTable')[1]).toBe('1 pending invite in Acme')
  })

  test('is shown by its own name', async () => {
    const wrapper = await mount(
      MembersTable,
      '/workspaces/users/workspace/1/',
      [user(1, 'ADMIN'), user(2, 'MEMBER'), user(3, 'VIEWER'), user(4, 'GUEST')]
    )
    expect(roles(wrapper)).toEqual([
      'permission.admin',
      'permission.member',
      'roles.viewer.name',
      'roles.guest.name',
    ])
  })
})
