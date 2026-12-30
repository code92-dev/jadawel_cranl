import { BOOTSTRAP_SCRIPT } from '@jadawel/modules/arabase/views/utils/pageDocument'

/**
 * Runs the real runtime with a stand-in window, so these tests see what a page
 * sees and what the embedding page receives.
 */
function startRuntime() {
  const outbox = []
  const ready = []
  const port = { postMessage: (message) => outbox.push(message) }
  class FakeChannel {
    constructor() {
      this.port1 = port
      this.port2 = { theOtherEnd: true }
    }
  }
  const root = document.createElement('html')
  const fakeWindow = {
    parent: {
      postMessage: (message, target, transfer) =>
        ready.push({ message, transfer }),
    },
    crypto: globalThis.crypto,
    addEventListener: vi.fn(),
    console: { error: vi.fn(), warn: vi.fn() },
  }
  const fakeDocument = {
    documentElement: root,
    body: null,
    readyState: 'complete',
    addEventListener: () => {},
  }
  new Function(
    'window',
    'document',
    'MessageChannel',
    'console',
    BOOTSTRAP_SCRIPT
  )(fakeWindow, fakeDocument, FakeChannel, fakeWindow.console)
  return {
    jadawel: fakeWindow.jadawel,
    window: fakeWindow,
    root,
    outbox,
    port,
    ready,
    receive: (message) => port.onmessage({ data: message }),
  }
}

const state = (overrides = {}) => ({
  type: 'jadawel:state',
  payload: {
    app: {
      id: 3,
      name: 'Shop',
      locale: 'ar',
      dir: 'rtl',
      canSave: true,
      screens: [{ key: 'home' }, { key: 'invoices' }],
    },
    tables: {
      customers: {
        name: 'Customers',
        fields: [
          { id: 10, name: 'Name' },
          { id: 11, name: 'City' },
        ],
        can: { read: true, add: true, edit: true },
      },
    },
    route: { screen: 'home', params: {} },
    ...overrides,
  },
})

describe('the page runtime', () => {
  test('it answers a ping, and never hands its port to the page', () => {
    const { outbox, port, receive } = startRuntime()
    const taken = vi.fn()
    // What a page's code can do to MessagePort afterwards.
    port.postMessage = taken
    receive({ type: 'jadawel:ping' })
    expect(outbox).toEqual([{ type: 'jadawel:pong' }])
    expect(taken).not.toHaveBeenCalled()
  })

  test('hands over one port at once and listens to no window messages', () => {
    const { ready, window } = startRuntime()

    expect(ready).toEqual([
      {
        message: { type: 'jadawel:ready' },
        transfer: [{ theOtherEnd: true }],
      },
    ])
    // Whoever else can reach the window has nothing to talk to.
    const listened = window.addEventListener.mock.calls.map(([type]) => type)
    expect(listened).not.toContain('message')
  })

  test('ready resolves with the first state, and a handle keeps up', async () => {
    const { jadawel, receive, root } = startRuntime()
    const customers = jadawel.table('customers')
    expect(customers.can).toEqual({ read: false, add: false, edit: false })

    receive(state())
    await jadawel.ready
    expect(jadawel.app.name).toBe('Shop')
    expect(customers.can.add).toBe(true)
    expect(customers.fields.map((field) => field.name)).toEqual([
      'Name',
      'City',
    ])
    expect(root.getAttribute('dir')).toBe('rtl')

    receive(state({ tables: {} }))
    expect(customers.can.add).toBe(false)
  })

  test('a key that is a property of every object is an unknown table', () => {
    const { jadawel, receive } = startRuntime()
    receive(state())
    for (const key of ['constructor', '__proto__', 'toString']) {
      expect(jadawel.table(key).fields).toEqual([])
      expect(jadawel.table(key).can.read).toBe(false)
    }
  })

  test('rows come back by field name and by id', async () => {
    const { jadawel, receive, outbox } = startRuntime()
    receive(state())

    const page = jadawel.table('customers').list({ search: 'a' })
    expect(outbox.at(-1)).toEqual({
      type: 'jadawel:call',
      id: 1,
      method: 'list',
      table: 'customers',
      params: { search: 'a' },
    })
    receive({
      type: 'jadawel:result',
      id: 1,
      ok: true,
      value: {
        rows: [
          { id: 1, order: '1', version: 'ab', raw: { field_10: 'Noura' } },
        ],
        count: 40,
        page: 1,
        size: 1,
      },
    })

    expect(await page).toEqual({
      rows: [
        {
          id: 1,
          order: '1',
          version: 'ab',
          values: { Name: 'Noura' },
          raw: { field_10: 'Noura' },
        },
      ],
      count: 40,
      page: 1,
      size: 1,
    })
  })

  test('an answer that is faster than the state waits for the field names', async () => {
    const { jadawel, receive } = startRuntime()
    const answered = vi.fn()
    const row = jadawel.table('customers').get(1).then(answered)
    receive({
      type: 'jadawel:result',
      id: 1,
      ok: true,
      value: { id: 1, order: '1', version: 'ab', raw: { field_10: 'Noura' } },
    })
    await new Promise((resolve) => setTimeout(resolve))
    // Without the names the row would look empty, and a page could save that.
    expect(answered).not.toHaveBeenCalled()

    receive(state())
    await row
    expect(answered.mock.calls[0][0].values).toEqual({ Name: 'Noura' })
  })

  test('a row of a table whose fields are unknown is an error, not empty', async () => {
    const { jadawel, receive } = startRuntime()
    receive(state({ tables: {} }))
    const row = jadawel.table('customers').get(1)
    receive({
      type: 'jadawel:result',
      id: 1,
      ok: true,
      value: { id: 1, order: '1', version: 'ab', raw: { field_10: 'Noura' } },
    })
    await expect(row).rejects.toMatchObject({ code: 'failed' })
  })

  test('a save carries a request id, and an update the version it read', () => {
    const { jadawel, receive, outbox } = startRuntime()
    receive(state())
    const customers = jadawel.table('customers')

    customers.create({ Name: 'A' })
    customers.create({ Name: 'A' })
    const [first, second] = outbox.slice(-2)
    expect(first.params.requestId).toMatch(/^[0-9a-f]{32}$/)
    expect(second.params.requestId).not.toBe(first.params.requestId)

    customers.update(
      { id: 7, version: 'cd' },
      { Name: 'B' },
      { requestId: 'my-own-id' }
    )
    expect(outbox.at(-1).params).toEqual({
      rowId: 7,
      version: 'cd',
      values: { Name: 'B' },
      requestId: 'my-own-id',
    })
  })

  test('a failure rejects with its code and the row as it is now', async () => {
    const { jadawel, receive } = startRuntime()
    receive(state())
    const saving = jadawel
      .table('customers')
      .update({ id: 7, version: 'cd' }, { Name: 'B' })
    receive({
      type: 'jadawel:result',
      id: 1,
      ok: false,
      error: {
        code: 'conflict',
        message: 'Someone changed it',
        current: { id: 7, version: 'ef', raw: { field_10: 'C' } },
      },
    })

    await expect(saving).rejects.toMatchObject({
      code: 'conflict',
      message: 'Someone changed it',
      current: { id: 7, version: 'ef', values: { Name: 'C' } },
    })
  })

  test('values that are not data are an ordinary failure', async () => {
    const { jadawel, receive } = startRuntime()
    receive(state())
    const loop = {}
    loop.self = loop
    await expect(
      jadawel.table('customers').create({ Name: loop })
    ).rejects.toMatchObject({ code: 'invalid' })
  })

  test('only screens of the page can be asked for', () => {
    const { jadawel, receive, outbox } = startRuntime()
    receive(state())
    const sent = outbox.length

    jadawel.go('https://example.com')
    expect(outbox).toHaveLength(sent)

    jadawel.go('invoices', { customer: 5 })
    expect(outbox.at(-1)).toEqual({
      type: 'jadawel:go',
      screen: 'invoices',
      params: { customer: 5 },
    })
  })

  test('onRoute tells the first screen and every change until it is stopped', () => {
    const { jadawel, receive } = startRuntime()
    const seen = []
    const stop = jadawel.onRoute((route) => seen.push(route.screen))
    receive(state())
    receive({
      type: 'jadawel:route',
      payload: { screen: 'invoices', params: {} },
    })
    stop()
    receive({ type: 'jadawel:route', payload: { screen: 'home', params: {} } })

    expect(seen).toEqual(['home', 'invoices'])
    expect(jadawel.route.screen).toBe('home')
  })

  test('onChange fires after a save, and one broken callback stops nothing', () => {
    const { jadawel, receive, window } = startRuntime()
    receive(state())
    const seen = []
    jadawel.table('customers').onChange(() => {
      throw new Error('broken')
    })
    jadawel.table('invoices').onChange((change) => seen.push(change))
    receive({
      type: 'jadawel:change',
      payload: { table: 'customers', reason: 'save' },
    })

    expect(seen).toEqual([{ table: 'customers', reason: 'save' }])
    expect(window.console.error).toHaveBeenCalled()
  })

  test('onData still delivers late subscribers and refreshes', () => {
    const { jadawel, receive } = startRuntime()
    const payload = { fields: [], rows: [{ id: 1 }], view: { dir: 'ltr' } }
    receive({ type: 'jadawel:data', payload })
    const seen = []
    jadawel.onData((data) => seen.push(data.rows.length))
    receive({ type: 'jadawel:data', payload: { ...payload, rows: [] } })
    expect(seen).toEqual([1, 0])
  })
})
