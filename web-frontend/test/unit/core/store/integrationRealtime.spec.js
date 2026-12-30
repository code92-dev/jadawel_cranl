import { expect } from 'vitest'
import { RealTimeHandler } from '@jadawel/modules/core/plugins/realTimeHandler'

describe('integration changes that arrive through the live connection', () => {
  let store = null
  let handlers = null

  const integration = (id, values = {}) => ({
    id,
    application_id: 91,
    type: 'local_jadawel',
    name: `I${id}`,
    ...values,
  })
  const receive = (name, data) => handlers[name]({ store }, data)
  const application = () => store.getters['application/get'](91)
  const ids = () => application().integrations.map(({ id }) => id)

  beforeEach(() => {
    store = useNuxtApp().$store
    handlers = {}
    RealTimeHandler.prototype.registerCoreEvents.call({
      registerEvent: (name, handler) => {
        handlers[name] = handler
      },
    })
    store.commit('application/ADD_ITEM', {
      id: 91,
      type: 'builder',
      name: 'App',
      order: 1,
      workspace: { id: 1 },
      integrations: [integration(1), integration(2), integration(3)],
      pages: [],
      _: { selected: false, loading: false },
    })
  })

  afterEach(() => {
    store.commit('application/DELETE_ITEM', 91)
  })

  test('deleted and restored, once, at the same place', () => {
    receive('integration_deleted', { application_id: 91, integration_id: 2 })
    expect(ids()).toEqual([1, 3])

    const event = { integration: integration(2), before_id: 3 }
    receive('integration_created', event)
    receive('integration_created', event)
    expect(ids()).toEqual([1, 2, 3])
  })

  test('renamed', () => {
    receive('integration_updated', {
      integration: integration(2, { name: 'N' }),
    })
    expect(application().integrations[1].name).toBe('N')
  })

  test('moved before another one, and to the end', () => {
    const move = (id, beforeId) =>
      receive('integration_moved', {
        application_id: 91,
        integration_id: id,
        before_id: beforeId,
      })

    move(3, 1)
    expect(ids()).toEqual([3, 1, 2])
    move(3, null)
    expect(ids()).toEqual([1, 2, 3])
    // Not there, for instance because it's in the trash.
    move(9, 1)
    expect(ids()).toEqual([1, 2, 3])
  })

  test('an application that is not loaded is skipped', () => {
    receive('integration_deleted', { application_id: 500, integration_id: 1 })
    receive('integration_updated', {
      integration: integration(1, { application_id: 500 }),
    })
    expect(ids()).toEqual([1, 2, 3])
  })
})
