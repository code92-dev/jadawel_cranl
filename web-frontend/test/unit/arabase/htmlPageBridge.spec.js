import {
  MAX_ACTIVE_CALLS,
  MAX_CALL_SIZE,
  MAX_WAITING_CALLS,
  checkCall,
  createPageBridge,
} from '@jadawel/modules/arabase/views/utils/pageBridge'
import {
  describePageError,
  runPageCall,
} from '@jadawel/modules/arabase/views/utils/pageCalls'
import {
  normaliseParams,
  readPageRoute,
  writePageRoute,
} from '@jadawel/modules/arabase/views/utils/pageRoute'

const flush = () => new Promise((resolve) => setTimeout(resolve))

describe('checkCall', () => {
  const update = {
    method: 'update',
    table: 'customers',
    params: {
      rowId: 7,
      version: 'ab12',
      values: { Name: 'x' },
      requestId: 'request-1',
    },
  }

  test('keeps only what a call is made of', () => {
    expect(
      checkCall({ ...update, url: '/admin/', headers: { Authorization: 'x' } })
    ).toEqual({
      method: 'update',
      table: 'customers',
      rowId: 7,
      version: 'ab12',
      values: { Name: 'x' },
      requestId: 'request-1',
    })
    expect(
      checkCall({
        method: 'list',
        table: 'customers',
        params: { search: 'a', page: 2, include: 'secret' },
      }).query
    ).toEqual({ search: 'a', page: 2 })
  })

  test.each([
    ['an unknown method', { method: 'delete' }],
    ['a method of every object', { method: 'constructor' }],
    ['a path as table', { table: '../../admin' }],
    ['a table that is not text', { table: { toString: () => 'customers' } }],
    ['no params', { params: null }],
    ['a path as row id', { params: { ...update.params, rowId: '7/../8' } }],
    ['a negative row id', { params: { ...update.params, rowId: -1 } }],
    ['no version', { params: { ...update.params, version: undefined } }],
    ['values that are a list', { params: { ...update.params, values: [] } }],
    ['no request id', { params: { ...update.params, requestId: '' } }],
    [
      'a huge message',
      {
        params: {
          ...update.params,
          values: { Name: 'x'.repeat(MAX_CALL_SIZE) },
        },
      },
    ],
  ])('refuses %s', (name, change) => {
    expect(checkCall({ ...update, ...change })).toBeNull()
  })
})

describe('createPageBridge', () => {
  const setup = (runCall = vi.fn(() => Promise.resolve({}))) => {
    const sent = []
    const port = { postMessage: (m) => sent.push(m), close: vi.fn() }
    const bridge = createPageBridge({
      port,
      runCall,
      describeError: (error) => ({ code: error.code || error }),
      onGo: vi.fn(),
      onHeight: vi.fn(),
    })
    const list = (id) =>
      port.onmessage({
        data: {
          type: 'jadawel:call',
          id,
          method: 'list',
          table: 'customers',
          params: {},
        },
      })
    return { sent, port, bridge, runCall, list }
  }

  test('only so many calls run at once, the rest wait, too many are refused', async () => {
    const finish = []
    const { list, runCall, sent } = setup(
      vi.fn(() => new Promise((resolve) => finish.push(resolve)))
    )
    const total = MAX_ACTIVE_CALLS + MAX_WAITING_CALLS
    for (let id = 1; id <= total + 1; id++) {
      list(id)
    }

    expect(runCall).toHaveBeenCalledTimes(MAX_ACTIVE_CALLS)
    expect(sent).toEqual([
      {
        type: 'jadawel:result',
        id: total + 1,
        ok: false,
        error: { code: 'rate_limited' },
      },
    ])

    finish[0]({})
    await flush()
    expect(runCall).toHaveBeenCalledTimes(MAX_ACTIVE_CALLS + 1)
  })

  test('noise on the port is ignored', () => {
    const { port, sent, runCall } = setup()
    for (const data of [
      null,
      'text',
      [],
      {},
      { type: 'jadawel:unknown' },
      { type: 'jadawel:call', id: 'x' },
      { type: 'jadawel:call' },
    ]) {
      port.onmessage({ data })
    }
    expect(sent).toEqual([])
    expect(runCall).not.toHaveBeenCalled()
  })

  test('after closing nothing is sent, not even a late answer', async () => {
    let finish
    const { bridge, list, sent, port } = setup(
      () => new Promise((resolve) => (finish = resolve))
    )
    list(1)
    bridge.close()
    finish({ rows: ['private'] })
    await flush()
    bridge.send({ type: 'jadawel:data' })

    expect(sent).toEqual([])
    expect(port.close).toHaveBeenCalled()
  })
})

describe('runPageCall', () => {
  const call = {
    method: 'create',
    table: 'customers',
    values: { Name: 'x' },
    requestId: 'request-1',
  }

  test('a lost answer is asked for again with the same request id', async () => {
    const createRow = vi
      .fn()
      .mockRejectedValueOnce(new Error('Network Error'))
      .mockResolvedValueOnce({ data: { id: 1 } })

    expect(await runPageCall({ createRow }, 3, call, [0, 0])).toEqual({ id: 1 })
    expect(createRow.mock.calls[1]).toEqual(createRow.mock.calls[0])
    expect(createRow.mock.calls[0][2].requestId).toBe('request-1')
  })

  test('an answer, even a refusal, is final', async () => {
    const refusal = { response: { status: 403, data: {} } }
    const createRow = vi.fn().mockRejectedValue(refusal)
    await expect(runPageCall({ createRow }, 3, call, [0, 0])).rejects.toBe(
      refusal
    )
    expect(createRow).toHaveBeenCalledTimes(1)
  })
})

describe('describePageError', () => {
  const t = (key) => key

  test('only the code, the sentence, fields and the current row get through', () => {
    const error = {
      config: { headers: { Authorization: 'JWT secret' } },
      response: {
        status: 409,
        data: {
          code: 'conflict',
          fields: { Name: ['unknown', 'Too long.'] },
          current: { id: 1 },
          detail: 'SELECT * FROM database_table_1',
        },
      },
    }
    expect(describePageError(error, t)).toEqual({
      code: 'conflict',
      message: 'pageApp.errors.conflict',
      fields: { Name: ['pageApp.fieldErrors.unknown', 'Too long.'] },
      current: { id: 1 },
    })
  })

  test.each([
    [{ request: {} }, 'offline'],
    [new Error('bug'), 'failed'],
    [{ response: { status: 429, data: {} } }, 'rate_limited'],
    [{ response: { status: 500, data: '<html>' } }, 'failed'],
    [{ response: { status: 400, data: { code: 'made_up' } } }, 'failed'],
  ])('%o is %s', (error, code) => {
    expect(describePageError(error, t).code).toBe(code)
  })
})

describe('the page route', () => {
  const screens = [{ key: 'home' }, { key: 'invoices' }]

  test('goes into the address and comes back the same', () => {
    const route = {
      screen: 'invoices',
      params: { customer: 5, code: '007', name: 'نورة' },
    }
    const query = writePageRoute({ kept: '1', p_old: 'x' }, route)
    expect(query).toEqual({
      kept: '1',
      screen: 'invoices',
      p_customer: '5',
      p_code: '007',
      p_name: 'نورة',
    })
    expect(readPageRoute(query, screens)).toEqual(route)
  })

  test('an unknown screen is the first one, and no screens is none', () => {
    expect(readPageRoute({ screen: 'admin' }, screens).screen).toBe('home')
    expect(readPageRoute({ screen: ['home', 'x'] }, screens).screen).toBe(
      'home'
    )
    expect(readPageRoute({ screen: 'home', p_a: '1' }, [])).toEqual({
      screen: null,
      params: {},
    })
  })

  test('only short text and numbers are params, and only a few', () => {
    expect(
      normaliseParams({
        ok: 'yes',
        long: 'x'.repeat(201),
        object: {},
        'bad name': 'x',
        empty: '',
      })
    ).toEqual({ ok: 'yes' })
    const many = Object.fromEntries(
      Array.from({ length: 30 }, (_, i) => [`p${i}`, i])
    )
    expect(Object.keys(normaliseParams(many))).toHaveLength(10)
    expect(normaliseParams('x')).toEqual({})
  })
})
