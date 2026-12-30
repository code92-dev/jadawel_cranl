import { mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { isReactive, reactive } from 'vue'

import HtmlPageView from '@jadawel/modules/arabase/views/components/HtmlPageView'

/**
 * The component's job is containment, so that is what is asserted: the frame is
 * sandboxed without same-origin, data goes out only on the port the document
 * handed over, and messages from anywhere other than the frame are ignored.
 */
describe('HtmlPageView', () => {
  const database = { id: 1, workspace: { id: 1 } }
  const table = { id: 1 }
  const defaultFields = [
    { id: 10, name: 'Name', type: 'text' },
    { id: 11, name: 'Amount', type: 'number' },
  ]

  const mountView = async ({
    html = '<h1>hi</h1>',
    rows = [],
    fields = defaultFields,
    readOnly = false,
  } = {}) => {
    const getters = {
      'view/html_page/getLoading': false,
      'view/html_page/getLoaded': true,
      'view/html_page/getRows': rows,
      'view/html_page/getCount': rows.length,
      'view/html_page/getRowLimit': 200,
      'view/html_page/getTruncated': false,
    }

    return await mountSuspended(HtmlPageView, {
      props: {
        database,
        table,
        view: {
          id: 3,
          name: 'Report',
          type: 'html_page',
          html,
          content_security_policy: "default-src 'none'; connect-src 'none'",
          field_options: {},
        },
        fields,
        readOnly,
        storePrefix: '',
      },
      global: {
        mocks: {
          $store: { getters, dispatch: () => Promise.resolve() },
          $i18n: { locale: 'ar', localeProperties: { dir: 'rtl' } },
          $hasPermission: () => true,
        },
        // The onboarding panel is covered by its own spec, and mounting it here
        // would drag in SettingsModal and the auth store with it.
        stubs: { HtmlPageOnboarding: true, McpArtifactApprovalPanel: true },
      },
    })
  }

  test('an MCP approval above the page refreshes it', async () => {
    const wrapper = await mountView()
    const panel = wrapper.findComponent({ name: 'McpArtifactApprovalPanel' })

    expect(panel.props('readOnly')).toBe(false)
    expect(panel.props('canUpdate')).toBe(true)
    panel.vm.$emit('approved')
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  test('only an interactive page fills the window instead of growing', async () => {
    const wrapper = await mountView()
    expect(wrapper.classes()).not.toContain('html-page-view--app')

    await wrapper.setProps({
      view: {
        ...wrapper.props('view'),
        page_app: {
          enabled: true,
          kit: false,
          revision: 1,
          content_digest: 'digest-1',
        },
      },
    })
    expect(wrapper.classes()).toContain('html-page-view--app')
  })

  test('a visitor is not shown the MCP approval', async () => {
    const wrapper = await mountView({ readOnly: true })

    expect(
      wrapper.findComponent({ name: 'McpArtifactApprovalPanel' }).exists()
    ).toBe(false)
  })

  test('the frame is sandboxed and never gets same-origin back', async () => {
    const wrapper = await mountView()
    const frame = wrapper.find('iframe')

    expect(frame.exists()).toBe(true)
    // allow-scripts together with allow-same-origin would hand the untrusted
    // document this app's origin, and with it the viewer's session token.
    expect(frame.attributes('sandbox')).toBe('allow-scripts')
    expect(frame.attributes('sandbox')).not.toContain('allow-same-origin')
  })

  test('the policy is applied to the document that is rendered', async () => {
    const wrapper = await mountView()

    expect(wrapper.find('iframe').attributes('srcdoc')).toContain(
      'Content-Security-Policy'
    )
  })

  test('an empty page shows its owner how to get one written', async () => {
    const wrapper = await mountView({ html: '' })

    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'HtmlPageOnboarding' }).exists()).toBe(
      true
    )
  })

  test('a visitor on an empty public page is not shown the setup steps', async () => {
    // The panel lists the workspace's MCP endpoint and offers to mint a key.
    // None of that is a visitor's business, and the endpoint list behind it
    // needs an account anyway.
    const wrapper = await mountView({ html: '', readOnly: true })

    expect(wrapper.findComponent({ name: 'HtmlPageOnboarding' }).exists()).toBe(
      false
    )
    expect(wrapper.find('.html-page-view__state').exists()).toBe(true)
  })

  test('rows are keyed by field name as the runtime contract promises', async () => {
    const wrapper = await mountView({
      rows: [{ id: 1, order: '1', field_10: 'Acme', field_11: '42' }],
    })

    const [row] = wrapper.vm.payload.rows
    expect(row.values).toEqual({ Name: 'Acme', Amount: '42' })
    expect(row.raw).toEqual({ field_10: 'Acme', field_11: '42' })
    expect(row.id).toBe(1)
  })

  test('a missing value arrives as null rather than undefined', async () => {
    const wrapper = await mountView({ rows: [{ id: 1, order: '1' }] })

    expect(wrapper.vm.payload.rows[0].values).toEqual({
      Name: null,
      Amount: null,
    })
  })

  test('hidden fields are kept out of the payload', async () => {
    const wrapper = await mountView()
    await wrapper.setProps({
      view: {
        ...wrapper.props('view'),
        field_options: { 11: { hidden: true, order: 1 } },
      },
    })

    expect(wrapper.vm.payload.fields.map((f) => f.name)).toEqual(['Name'])
  })

  test("without options on the view, the store's field options apply", async () => {
    // In the app the view object carries no `field_options`; the store loads
    // them next to the feed.
    const wrapper = await mountView()
    wrapper.vm.$store.getters['view/html_page/getAllFieldOptions'] = {
      10: { hidden: false, order: 2 },
      11: { hidden: false, order: 1 },
    }
    await wrapper.setProps({
      view: { ...wrapper.props('view'), field_options: undefined },
    })

    expect(wrapper.vm.payload.fields.map((f) => f.name)).toEqual([
      'Amount',
      'Name',
    ])
  })

  test('a click inside the frame closes the popups the header opened', async () => {
    // The frame keeps its clicks, so a header popup's click-outside handler
    // only hears one if the component replays it when focus moves in.
    const wrapper = await mountView()
    const frame = wrapper.find('iframe').element
    const clicks = vi.fn()
    frame.addEventListener('click', clicks)
    vi.spyOn(document, 'activeElement', 'get').mockReturnValue(frame)
    vi.useFakeTimers()

    window.dispatchEvent(new Event('blur'))
    vi.runAllTimers()

    vi.useRealTimers()
    vi.restoreAllMocks()
    expect(clicks).toHaveBeenCalledTimes(1)
  })

  test('the page is told which direction to render in', async () => {
    // Direction comes from `<html dir>`, which the arabase plugin drives from
    // the locale. Reading it off `$i18n.localeProperties` instead looked right
    // and silently pinned every page to ltr, Arabic included, because that
    // property is undefined in the Options API.
    const previous = document.documentElement.dir
    document.documentElement.dir = 'rtl'

    try {
      const wrapper = await mountView()
      expect(wrapper.vm.payload.view.dir).toBe('rtl')
      expect(wrapper.vm.payload.view.locale).toBe('ar')
    } finally {
      document.documentElement.dir = previous
    }
  })

  test('direction falls back to ltr when the document says nothing', async () => {
    const previous = document.documentElement.dir
    document.documentElement.dir = ''

    try {
      const wrapper = await mountView()
      expect(wrapper.vm.payload.view.dir).toBe('ltr')
    } finally {
      document.documentElement.dir = previous
    }
  })

  /** A document that connects the way the runtime does. */
  const connect = (wrapper, source) => {
    const frame = wrapper.vm.$refs.frame
    // The test environment gives a detached iframe a null contentWindow, so it
    // is stubbed rather than driven through a real frame.
    if (!frame.contentWindow) {
      Object.defineProperty(frame, 'contentWindow', {
        value: {},
        configurable: true,
      })
    }
    const sent = []
    const port = {
      postMessage: (message) => sent.push(message),
      close: vi.fn(),
      onmessage: null,
      onclose: null,
    }
    wrapper.vm.onMessage({
      source: source === undefined ? frame.contentWindow : source,
      data: { type: 'jadawel:ready' },
      ports: [port],
    })
    return { frame, port, sent, say: (data) => port.onmessage?.({ data }) }
  }
  const ofType = (sent, type) => sent.filter((message) => message.type === type)

  test('a height from the frame is applied but bounded', async () => {
    const { frame, say } = connect(await mountView())

    say({ type: 'jadawel:height', height: 500 })
    expect(frame.style.height).toBe('500px')

    // A page must not be able to stretch the app's layout without limit.
    say({ type: 'jadawel:height', height: 10 ** 9 })
    expect(frame.style.height).toBe('20000px')
  })

  test('what is posted is plain data, not a reactive proxy', async () => {
    // Regression: `payload` is assembled from store state, so in the real app
    // its objects are Vue reactive Proxies. Chrome's postMessage refuses to
    // structured-clone a Proxy, so every send() threw DataCloneError and the
    // page received nothing — while every assertion about how `payload` is
    // *built* still passed.
    //
    // Asserted as "not reactive" rather than "structuredClone does not throw":
    // Node's structuredClone happily reads through a Proxy, so the browser's
    // actual failure cannot be reproduced here. Plainness is the property that
    // makes it safe, and it is checkable in both.
    //
    // The file field is the point. Scalar cells come out of the store as plain
    // strings and stay plain through `.map()`, so a fixture of text and number
    // columns cannot fail this — it is object-valued cells (file, select,
    // link_row) that arrive as reactive Proxies and poison the whole payload.
    const { sent } = connect(
      await mountView({
        fields: [...defaultFields, { id: 12, name: 'Photo', type: 'file' }],
        rows: reactive([
          {
            id: 1,
            order: '1',
            field_10: 'Acme',
            field_11: '42',
            field_12: [{ url: 'https://files/a.png', visible_name: 'a.png' }],
          },
        ]),
      })
    )

    const [data] = ofType(sent, 'jadawel:data')
    const values = data.payload.rows[0].values
    expect(isReactive(values.Photo)).toBe(false)
    expect(isReactive(values.Photo[0])).toBe(false)
    expect(values.Photo).toEqual([
      { url: 'https://files/a.png', visible_name: 'a.png' },
    ])
    expect(values.Name).toBe('Acme')
  })

  test('a message from another window connects nothing', async () => {
    const wrapper = await mountView()
    const { sent, port } = connect(wrapper, window)

    expect(sent).toEqual([])
    expect(port.onmessage).toBeNull()
  })

  test('a second document in the same frame gets no data and no calls', async () => {
    // A document can send its frame to another address; the window stays the
    // same one, now without our policy.
    const wrapper = await mountView({ rows: [{ id: 1, field_10: 'Acme' }] })
    const first = connect(wrapper)
    expect(ofType(first.sent, 'jadawel:data')).toHaveLength(1)

    const second = connect(wrapper)
    expect(second.sent).toEqual([])
    expect(second.port.onmessage).toBeNull()
  })

  test('a frame that left gets our document back, then is stopped', async () => {
    const wrapper = await mountView()
    const { port } = connect(wrapper)
    const first = wrapper.find('iframe').element

    await wrapper.find('iframe').trigger('load')
    expect(wrapper.find('iframe').element).toBe(first)

    await wrapper.find('iframe').trigger('load')
    expect(port.close).toHaveBeenCalled()
    expect(wrapper.find('iframe').element).not.toBe(first)

    for (let i = 0; i < 2; i++) {
      await wrapper.find('iframe').trigger('load')
      await wrapper.find('iframe').trigger('load')
    }
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
  })

  test('a document that left before it finished loading is noticed', async () => {
    const wrapper = await mountView()
    const first = wrapper.find('iframe').element
    const { port } = connect(wrapper)

    // Where the browser tells: the port of a document that is gone closes.
    port.onclose()
    await flushPromises()
    expect(port.close).toHaveBeenCalled()
    expect(wrapper.find('iframe').element).not.toBe(first)

    // Our own closing is not the document leaving.
    expect(port.onclose).toBeNull()
  })

  test('a document that does not answer is covered until it does', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    try {
      const wrapper = await mountView()
      const { sent, say } = connect(wrapper)
      const cover = () => wrapper.find('.html-page-view__cover').exists()
      const wait = async (ms) => {
        vi.advanceTimersByTime(ms)
        await flushPromises()
      }

      await wait(3000)
      expect(ofType(sent, 'jadawel:ping')).toHaveLength(3)
      say({ type: 'jadawel:pong' })
      await wait(3000)
      expect(cover()).toBe(false)
      await wait(3000)
      expect(cover()).toBe(true)
      const frame = wrapper.find('iframe').element

      // Only busy: it goes on where it was.
      say({ type: 'jadawel:pong' })
      await flushPromises()
      expect(cover()).toBe(false)
      expect(wrapper.find('iframe').element).toBe(frame)

      // This window slept, so nobody could have answered.
      vi.setSystemTime(Date.now() + 60 * 60 * 1000)
      await wait(1000)
      expect(cover()).toBe(false)

      await wait(6000)
      expect(cover()).toBe(true)
      await wrapper.find('.html-page-view__cover button').trigger('click')
      expect(cover()).toBe(false)
      expect(wrapper.find('iframe').element).not.toBe(frame)
    } finally {
      vi.useRealTimers()
    }
  })

  test('a page without settings is told it is view-only and may call nothing', async () => {
    const wrapper = await mountView()
    const { sent, say } = connect(wrapper)

    const [state] = ofType(sent, 'jadawel:state')
    expect(state.payload.app).toMatchObject({
      canSave: false,
      reason: 'off',
      user: null,
      screens: [],
    })
    expect(state.payload.tables).toEqual({})

    say({
      type: 'jadawel:call',
      id: 1,
      method: 'list',
      table: 'customers',
      params: {},
    })
    await flushPromises()
    const [result] = ofType(sent, 'jadawel:result')
    expect(result).toMatchObject({ id: 1, ok: false })
    expect(result.error.code).toBe('not_approved')
  })
})

describe('HtmlPageView with app settings', () => {
  const runtime = {
    can_save: true,
    reason: null,
    user: { name: 'Noura' },
    screens: [
      { key: 'home', title: 'Home' },
      { key: 'invoices', title: 'Invoices' },
    ],
    tables: {
      customers: {
        name: 'Customers',
        fields: [{ id: 10, name: 'Name', type: 'text' }],
        can: { read: true, add: true, edit: true },
      },
    },
  }

  const mountApp = async ({
    query = {},
    client = {},
    getters = {},
    store = (getters) => getters,
  } = {}) => {
    const push = vi.fn()
    const dispatch = vi.fn(() => Promise.resolve())
    const wrapper = await mountSuspended(HtmlPageView, {
      // `$route` cannot be mocked here; the real router is put on the address.
      route: `/?${new URLSearchParams(query)}`,
      props: {
        database: { id: 1, workspace: { id: 1 } },
        table: { id: 1 },
        view: {
          id: 3,
          name: 'Shop',
          type: 'html_page',
          html: '<h1>hi</h1>',
          content_security_policy: "default-src 'none'; connect-src 'none'",
          field_options: {},
          page_app: {
            enabled: true,
            kit: false,
            revision: 1,
            content_digest: 'digest-1',
          },
        },
        fields: [],
        storePrefix: '',
      },
      global: {
        mocks: {
          $store: {
            getters: store({
              'view/html_page/getLoading': false,
              'view/html_page/getLoaded': true,
              'view/html_page/getRows': [],
              'view/html_page/getApp': { runtime, content_digest: 'digest-1' },
              'view/html_page/getAppViewId': 3,
              ...getters,
            }),
            dispatch,
          },
          $i18n: { locale: 'ar' },
          $client: client,
          $router: { push },
          $hasPermission: () => true,
        },
        stubs: {
          HtmlPageOnboarding: true,
          McpArtifactApprovalPanel: true,
          PageAppApprovalPanel: true,
        },
      },
    })
    const frame = wrapper.vm.$refs.frame
    if (!frame.contentWindow) {
      Object.defineProperty(frame, 'contentWindow', { value: {} })
    }
    const sent = []
    const port = {
      postMessage: (message) => sent.push(message),
      close: () => {},
      onmessage: null,
    }
    wrapper.vm.onMessage({
      source: frame.contentWindow,
      data: { type: 'jadawel:ready' },
      ports: [port],
    })
    const say = (data) => port.onmessage({ data })
    return { wrapper, frame, sent, say, push, dispatch }
  }
  const last = (sent, type) =>
    sent.filter((message) => message.type === type).pop()

  test('the page learns its tables and screen, never a token or address', async () => {
    const { sent } = await mountApp({
      query: { screen: 'invoices', p_customer: '5', token: 'secret-token' },
    })
    const { payload } = last(sent, 'jadawel:state')

    expect(payload.app).toMatchObject({
      canSave: true,
      user: { name: 'Noura' },
    })
    expect(payload.tables.customers.can.edit).toBe(true)
    expect(payload.route).toEqual({
      screen: 'invoices',
      params: { customer: 5 },
    })
    expect(JSON.stringify(sent)).not.toContain('secret-token')
  })

  test("going to a screen changes only the page's part of the address", async () => {
    const { say, push } = await mountApp({
      query: { screen: 'home', p_old: '1', kept: 'x' },
    })

    say({ type: 'jadawel:go', screen: 'invoices', params: { customer: 5 } })
    expect(push).toHaveBeenCalledWith({
      query: { screen: 'invoices', p_customer: '5', kept: 'x' },
    })

    // Not a screen of this page, nor any shape the router could take.
    push.mockClear()
    for (const screen of [
      '/admin/users',
      'https://example.com',
      { name: 'login' },
      ['invoices'],
      null,
    ]) {
      say({ type: 'jadawel:go', screen, params: {} })
    }
    expect(push).not.toHaveBeenCalled()
  })

  test('a page cannot flood the history', async () => {
    const { say, push } = await mountApp()
    for (let i = 1; i <= 100; i++) {
      say({ type: 'jadawel:go', screen: 'invoices', params: { page: i } })
    }
    expect(push).toHaveBeenCalledTimes(20)
  })

  test('a save goes to the server, is announced and reloads the feed', async () => {
    const post = vi.fn(() =>
      Promise.resolve({ data: { id: 7, version: 'ab', raw: {} } })
    )
    const { say, sent, dispatch } = await mountApp({ client: { post } })

    say({
      type: 'jadawel:call',
      id: 1,
      method: 'create',
      table: 'customers',
      params: { values: { Name: 'Noura' }, requestId: 'request-1' },
    })
    await flushPromises()

    expect(post).toHaveBeenCalledWith(
      '/arabase/pages/3/app/tables/customers/rows/',
      { values: { Name: 'Noura' }, request_id: 'request-1' },
      { params: { document: 'digest-1' } }
    )
    expect(last(sent, 'jadawel:result')).toMatchObject({
      id: 1,
      ok: true,
      value: { id: 7 },
    })
    expect(last(sent, 'jadawel:change').payload).toEqual({
      table: 'customers',
      reason: 'save',
    })
    expect(dispatch).toHaveBeenCalledWith(
      'view/html_page/fetch',
      expect.objectContaining({ view: expect.objectContaining({ id: 3 }) })
    )
  })

  test('a window on an older document is told to reload and gets no tables', async () => {
    const { sent } = await mountApp({
      getters: {
        'view/html_page/getApp': { runtime, content_digest: 'digest-2' },
      },
    })
    const { payload } = last(sent, 'jadawel:state')
    expect(payload.app).toMatchObject({ canSave: false, reason: 'stale' })
    expect(payload.tables).toEqual({})
  })

  test('the page starts again when its rights change', async () => {
    let current
    const { wrapper } = await mountApp({
      store: (getters) => (current = reactive(getters)),
    })
    const first = wrapper.find('iframe').element

    // The same rights with a renamed table: nothing to start again for.
    const renamed = structuredClone(runtime)
    renamed.tables.customers.name = 'Clients'
    current['view/html_page/getApp'] = {
      runtime: renamed,
      content_digest: 'digest-1',
    }
    await flushPromises()
    expect(wrapper.find('iframe').element).toBe(first)

    current['view/html_page/getApp'] = {
      runtime: {
        ...runtime,
        can_save: false,
        reason: 'not_approved',
        tables: {},
      },
      content_digest: 'digest-1',
    }
    await flushPromises()
    expect(wrapper.find('iframe').element).not.toBe(first)
  })

  test('the frame of an app keeps its own height', async () => {
    const { frame, say, wrapper } = await mountApp()
    say({ type: 'jadawel:height', height: 5000 })
    expect(frame.style.height).toBe('')
    expect(wrapper.classes()).toContain('html-page-view--app')
  })

  test('on a public link the settings are ignored', async () => {
    const { sent, say } = await mountApp({
      getters: { 'page/view/public/getIsPublic': true },
    })
    const { payload } = last(sent, 'jadawel:state')
    expect(payload.app).toMatchObject({ canSave: false, reason: 'public' })
    expect(payload.app.id).toBeNull()
    expect(payload.app.screens).toEqual([])
    expect(payload.tables).toEqual({})

    say({
      type: 'jadawel:call',
      id: 1,
      method: 'create',
      table: 'customers',
      params: { values: {}, requestId: 'request-1' },
    })
    await flushPromises()
    expect(last(sent, 'jadawel:result').error.code).toBe('not_allowed')
  })
})
