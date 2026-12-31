import { followPage } from '@jadawel/modules/arabase/views/utils/livePage'

class Realtime {
  constructor() {
    this.events = {}
    this.connect = vi.fn()
    this.subscribe = vi.fn()
    this.unsubscribe = vi.fn()
  }

  registerEvent(type, callback) {
    this.events[type] = [...(this.events[type] || []), callback]
  }

  say(type, data) {
    for (const callback of this.events[type] || []) {
      callback({}, data)
    }
  }
}

describe('a page with an address of its own, while it is open', () => {
  let realtime
  let on
  let stop

  beforeEach(() => {
    vi.useFakeTimers()
    realtime = new Realtime()
    on = { view: vi.fn(), fields: vi.fn(), rows: vi.fn() }
    stop = followPage(realtime, { viewId: 3, tableId: 7 }, on)
  })
  afterEach(() => vi.useRealTimers())

  test('listens to the table of the page', () => {
    expect(realtime.connect).toHaveBeenCalled()
    expect(realtime.subscribe).toHaveBeenCalledWith('table', { table_id: 7 })
  })

  test('takes a change of this page, not of another', () => {
    realtime.say('view_updated', { view: { id: 4, html: 'other' } })
    expect(on.view).not.toHaveBeenCalled()
    realtime.say('view_updated', { view: { id: 3, html: 'new' } })
    expect(on.view).toHaveBeenCalledWith({ id: 3, html: 'new' })
  })

  test('is told once about a run of rows, and about fields of its table', () => {
    for (const type of ['rows_created', 'rows_updated', 'rows_deleted']) {
      realtime.say(type, { table_id: 7, rows: [] })
      realtime.say(type, { table_id: 8, rows: [] })
    }
    vi.runAllTimers()
    expect(on.rows).toHaveBeenCalledTimes(1)

    realtime.say('field_created', { field: { id: 1, table_id: 8 } })
    expect(on.fields).not.toHaveBeenCalled()
    realtime.say('field_created', { field: { id: 1, table_id: 7 } })
    realtime.say('field_deleted', { field_id: 1, table_id: 7 })
    expect(on.fields).toHaveBeenCalledTimes(2)
  })

  test('hears nothing more once it is closed', () => {
    realtime.say('rows_created', { table_id: 7, rows: [] })
    stop()
    realtime.say('view_updated', { view: { id: 3 } })
    vi.runAllTimers()
    expect(on.view).not.toHaveBeenCalled()
    expect(on.rows).not.toHaveBeenCalled()
    expect(realtime.unsubscribe).toHaveBeenCalledWith('table', { table_id: 7 })
  })
})
