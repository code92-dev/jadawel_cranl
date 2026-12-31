import flushPromises from 'flush-promises'

import { TestApp } from '@jadawel/test/helpers/testApp'
import { registerRealtimeEvents } from '@jadawel/modules/arabase/realtime'
import { RealTimeHandler } from '@jadawel/modules/core/plugins/realTimeHandler'
import UndoRedoToast from '@jadawel/modules/core/components/toasts/UndoRedoToast'
import { notifyIf } from '@jadawel/modules/core/utils/error'

const NEW_PERMISSIONS = [{ name: 'viewer_role', permissions: {} }]

/** The role of somebody changes while they have the workspace open. */
describe('A role that changes while the page is open', () => {
  let testApp = null
  let store = null
  let realtime = null

  beforeEach(async () => {
    testApp = new TestApp()
    store = testApp.store
    testApp.authenticate({ id: 1, first_name: 'Reader', preferences: {} })
    realtime = new RealTimeHandler({ store })
    testApp.mock
      .onGet('/workspaces/1/permissions/')
      .reply(200, [{ name: 'basic', permissions: {} }])
    const member = { id: 10, user_id: 1, permissions: 'MEMBER' }
    const other = { id: 20, user_id: 2, permissions: 'MEMBER' }
    await store.dispatch('workspace/forceCreate', {
      id: 1,
      name: 'Acme',
      order: 1,
      permissions: 'MEMBER',
      users: [member, other],
    })
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  const workspace = () => store.getters['workspace/get'](1)

  const open = async () => {
    await store.dispatch('workspace/fetchPermissions', workspace())
    store.commit('workspace/SET_SELECTED', workspace())
  }

  const receive = async (id, permissions) => {
    for (const callback of realtime.events.group_user_updated) {
      callback(realtime.context, {
        id: id * 10,
        workspace_id: 1,
        workspace_user: { id: id * 10, user_id: id, permissions },
      })
    }
    await flushPromises()
  }

  test('loads the new permissions and asks to reload the page', async () => {
    await open()
    testApp.mock.onGet('/workspaces/1/permissions/').reply(200, NEW_PERMISSIONS)

    await receive(1, 'VIEWER')

    expect(workspace()._.permissions).toEqual(NEW_PERMISSIONS)
    expect(workspace().permissions).toBe('VIEWER')
    expect(store.state.toast.permissionsUpdated).toBe(true)
  })

  test('still asks to reload the page when loading them fails', async () => {
    await open()
    testApp.mock.onGet('/workspaces/1/permissions/').reply(500)

    await receive(1, 'VIEWER')

    expect(workspace().permissions).toBe('VIEWER')
    expect(store.state.toast.permissionsUpdated).toBe(true)
  })

  test('is nothing for the others, nor when the role stays the same', async () => {
    await open()
    const requests = testApp.mock.history.get.length

    await receive(2, 'VIEWER')
    await receive(1, 'MEMBER')

    expect(testApp.mock.history.get).toHaveLength(requests)
    expect(store.state.toast.permissionsUpdated).toBe(false)
  })

  test('a guest whose tables change is asked to reload too', async () => {
    const receiveAccess = async (workspaceId) => {
      for (const callback of realtime.events.table_access_updated) {
        callback(realtime.context, { workspace_id: workspaceId })
      }
      await flushPromises()
    }
    registerRealtimeEvents(realtime)

    // Not open yet, or another workspace.
    await receiveAccess(1)
    await receiveAccess(99)
    expect(testApp.mock.history.get).toHaveLength(0)
    expect(store.state.toast.permissionsUpdated).toBe(false)

    await open()
    testApp.mock.onGet('/workspaces/1/permissions/').reply(200, NEW_PERMISSIONS)
    await receiveAccess(1)
    expect(workspace()._.permissions).toEqual(NEW_PERMISSIONS)
    expect(store.state.toast.permissionsUpdated).toBe(true)
  })

  test('needs no message for a workspace that is not open', async () => {
    await receive(1, 'VIEWER')
    expect(workspace().permissions).toBe('VIEWER')
    expect(store.state.toast.permissionsUpdated).toBe(false)
  })

  test('a refused change says that the right is missing', async () => {
    testApp.mock
      .onPost('/refused/')
      .reply(401, { error: 'PERMISSION_DENIED', detail: 'no' })
    try {
      await store.$client.post('/refused/')
    } catch (error) {
      notifyIf(error)
    }
    expect(store.state.toast.items[0].title).toBe(
      'clientHandler.permissionDeniedTitle'
    )
  })

  test.each(['undo', 'redo'])('a refused %s says the same', async (name) => {
    testApp.mock
      .onPatch(`/user/${name}/`)
      .reply(200, { actions: [], result_code: 'PERMISSION_DENIED' })
    await store.dispatch(`undoRedo/${name}`, { showLoadingToast: false })

    const wrapper = await testApp.mount(UndoRedoToast, {
      props: { state: store.getters['toast/undoRedoState'] },
    })
    expect(wrapper.text()).toContain('undoRedoToast.permissionDenied')
  })
})
