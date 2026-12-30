import {
  state,
  mutations,
  actions,
  getters,
} from '@jadawel/modules/arabase/views/store/htmlPageView'

/**
 * Characterizes the page view's row feed store together with the row service
 * it calls. The service is not mocked: the `$client` is the seam, so these
 * tests pin the exact request the store ends up making. Pinned before the
 * store and service are restructured.
 */
describe('htmlPageView store', () => {
  const feed = {
    results: [{ id: 1 }],
    count: 1,
    row_limit: 200,
    truncated: true,
  }

  let client
  let commit

  const fetch = (rootGetters, view = { id: 5 }) =>
    actions.fetch.call({ $client: client }, { commit, rootGetters }, { view })

  beforeEach(() => {
    client = { get: vi.fn().mockResolvedValue({ data: feed }) }
    commit = vi.fn()
  })

  test('fetches the authenticated feed and commits it between loading flags', async () => {
    await fetch({
      'page/view/public/getIsPublic': false,
      'page/view/public/getAuthToken': 'ignored',
    })

    expect(client.get).toHaveBeenCalledTimes(1)
    const [url, config] = client.get.mock.calls[0]
    expect(url).toBe('/database/views/html-page/5/')
    expect(Object.keys(config)).toEqual(['params'])
    expect(config.params).toBeInstanceOf(URLSearchParams)
    expect(config.params.toString()).toBe('')

    expect(commit.mock.calls).toEqual([
      ['SET_LOADING', true],
      [
        'SET_FEED',
        { rows: [{ id: 1 }], count: 1, rowLimit: 200, truncated: true },
      ],
      ['SET_LOADING', false],
    ])
  })

  test('treats an undefined public getter as an authenticated fetch', async () => {
    await fetch({})

    expect(client.get).toHaveBeenCalledTimes(1)
    const [url, config] = client.get.mock.calls[0]
    expect(url).toBe('/database/views/html-page/5/')
    expect(config).not.toHaveProperty('headers')
    expect(Object.keys(config)).toEqual(['params'])
  })

  test('fetches the public feed with the view authorization header', async () => {
    await fetch(
      {
        'page/view/public/getIsPublic': true,
        'page/view/public/getAuthToken': 'tok',
      },
      { id: 'slug' }
    )

    expect(client.get).toHaveBeenCalledTimes(1)
    const [url, config] = client.get.mock.calls[0]
    expect(url).toBe('/database/views/html-page/slug/public/rows/')
    expect(Object.keys(config)).toEqual(['params', 'headers'])
    expect(config.params.toString()).toBe('')
    expect(config.headers).toEqual({
      'Jadawel-View-Authorization': 'JWT tok',
    })
  })

  test('fetches the public feed without a header when there is no token', async () => {
    await fetch(
      {
        'page/view/public/getIsPublic': true,
        'page/view/public/getAuthToken': null,
      },
      { id: 'slug' }
    )

    expect(client.get).toHaveBeenCalledTimes(1)
    const [url, config] = client.get.mock.calls[0]
    expect(url).toBe('/database/views/html-page/slug/public/rows/')
    expect(config).not.toHaveProperty('headers')
    expect(Object.keys(config)).toEqual(['params'])
  })

  test('loads the field options with the feed when asked to', async () => {
    const fieldOptions = { 363: { hidden: false, order: 1 } }
    client.get.mockImplementation((url) =>
      Promise.resolve({
        data: url.endsWith('/field-options/')
          ? { field_options: fieldOptions }
          : feed,
      })
    )

    await actions.fetch.call(
      { $client: client },
      { commit, rootGetters: { 'page/view/public/getIsPublic': false } },
      { view: { id: 5 }, fieldOptions: true }
    )

    expect(client.get.mock.calls.map(([url]) => url)).toEqual([
      '/database/views/html-page/5/',
      '/database/views/5/field-options/',
    ])
    expect(commit).toHaveBeenCalledWith('SET_FIELD_OPTIONS', fieldOptions)
  })

  test('a public page never asks for field options', async () => {
    await actions.fetch.call(
      { $client: client },
      {
        commit,
        rootGetters: {
          'page/view/public/getIsPublic': true,
          'page/view/public/getAuthToken': 'tok',
        },
      },
      { view: { id: 'slug' }, fieldOptions: true }
    )

    expect(client.get).toHaveBeenCalledTimes(1)
    expect(commit.mock.calls.map(([name]) => name)).not.toContain(
      'SET_FIELD_OPTIONS'
    )
  })

  test('propagates a failed fetch and still clears the loading flag', async () => {
    const error = new Error('boom')
    client.get.mockRejectedValue(error)

    await expect(fetch({ 'page/view/public/getIsPublic': false })).rejects.toBe(
      error
    )

    expect(commit.mock.calls).toEqual([
      ['SET_LOADING', true],
      ['SET_LOADING', false],
    ])
  })

  test('SET_FEED marks the feed loaded and RESET restores the initial state', () => {
    const current = state()

    mutations.SET_LOADING(current, true)
    mutations.SET_FEED(current, {
      rows: [{ id: 1 }],
      count: 1,
      rowLimit: 200,
      truncated: true,
    })

    expect(current).toEqual({
      loading: true,
      loaded: true,
      rows: [{ id: 1 }],
      count: 1,
      rowLimit: 200,
      truncated: true,
      fieldOptions: {},
      app: null,
      appViewId: null,
      appRequest: 0,
    })

    mutations.RESET(current)

    // An answer that is still on its way is not taken for a new one.
    expect(current).toEqual({ ...state(), appRequest: 1 })
    expect(state()).toEqual({
      loading: false,
      loaded: false,
      rows: [],
      count: 0,
      rowLimit: 0,
      truncated: false,
      fieldOptions: {},
      app: null,
      appViewId: null,
      appRequest: 0,
    })
  })

  test('only the answer to the last question about the page counts', async () => {
    const current = state()
    const commit = (name, payload) => mutations[name](current, payload)
    const answers = []
    const fetchApp = (contentDigest) =>
      actions.fetchApp.call(
        {
          $client: {
            get: () => new Promise((resolve) => answers.push(resolve)),
          },
        },
        { commit, state: current },
        { viewId: 5, contentDigest }
      )
    const app = (digest) => ({ content_digest: digest })

    const first = fetchApp('a')
    const second = fetchApp('b')
    answers[1]({ data: app('b') })
    answers[0]({ data: app('a') })
    await Promise.all([first, second])
    expect(current.app).toEqual(app('b'))

    // The same document keeps what is known; another one never sees it.
    fetchApp('b')
    expect(current.app).toEqual(app('b'))
    fetchApp('c')
    expect(current.app).toBe(null)
  })

  test('getters return their fields', () => {
    const current = {
      loading: true,
      loaded: true,
      rows: [{ id: 3 }],
      count: 4,
      rowLimit: 50,
      truncated: true,
    }

    expect(getters.getLoading(current)).toBe(true)
    expect(getters.getLoaded(current)).toBe(true)
    expect(getters.getRows(current)).toBe(current.rows)
    expect(getters.getCount(current)).toBe(4)
    expect(getters.getRowLimit(current)).toBe(50)
    expect(getters.getTruncated(current)).toBe(true)
    expect(getters.getAllFieldOptions({ fieldOptions: { 1: {} } })).toEqual({
      1: {},
    })
  })

  test('reset commits RESET', () => {
    actions.reset({ commit })

    expect(commit.mock.calls).toEqual([['RESET']])
  })
})
