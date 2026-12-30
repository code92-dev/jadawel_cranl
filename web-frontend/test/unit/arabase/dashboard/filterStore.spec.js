import MockAdapter from 'axios-mock-adapter'
import flushPromises from 'flush-promises'

const filterWidget = (values = {}) => ({
  id: 5,
  type: 'filter',
  title: 'Status',
  dashboard_id: 9,
  order: '3',
  filter_type: 'choice',
  operator: 'any_of',
  targets: [{ widget_id: 1, field_id: 11 }],
  link_state: {
    widget_ids: [1],
    options: [{ value: 'Open' }, { value: 'Closed' }],
  },
  ...values,
})

const list = (id, dataSourceId) => ({
  id,
  type: 'records_list',
  title: 'List',
  dashboard_id: 9,
  order: String(id),
  data_source_id: dataSourceId,
})

const source = (id, tableId = 3) => ({
  id,
  type: 'local_jadawel_list_rows',
  schema: {},
  table_id: tableId,
})

describe('dashboard filters in the store', () => {
  let store = null
  let mock = null
  let widgets = null

  const dispatch = (name, payload) =>
    store.dispatch(`dashboardApplication/${name}`, payload)
  const values = () => store.getters['dashboardApplication/getFilterValues']
  const data = (id) =>
    store.getters['dashboardApplication/getDataForDataSource'](id)
  const sent = () =>
    mock.history.post
      .filter((request) => request.url.endsWith('/dispatch/'))
      .map((request) => [
        Number(request.url.match(/data-sources\/(\d+)/)[1]),
        JSON.parse(request.data).filters,
      ])

  const open = async (filterQuery = {}) => {
    await dispatch('fetchInitial', { dashboardId: 9, filterQuery })
    await flushPromises()
  }

  beforeEach(() => {
    const { $store, $client } = useNuxtApp()
    store = $store
    mock = new MockAdapter($client, { onNoMatch: 'throwException' })
    widgets = [list(1, 21), list(2, 22), filterWidget()]
    mock.onGet('/dashboard/9/widgets/').reply(() => [200, widgets])
    mock
      .onGet('/dashboard/9/data-sources/')
      .reply(200, [source(21), source(22)])
    mock.onPost(/dispatch\/$/).reply(200, { results: [] })
  })

  afterEach(() => {
    mock.restore()
    store.commit('dashboardApplication/RESET')
  })

  test('the address decides what the first load shows', async () => {
    await open({ filter_5: 'Open' })
    expect(values()).toEqual({ 5: ['Open'] })
    expect(sent()).toEqual([
      [21, { 5: ['Open'] }],
      [22, { 5: ['Open'] }],
    ])
  })

  test('picking a value reloads the linked widgets only', async () => {
    await open()
    expect(sent()).toEqual([
      [21, undefined],
      [22, undefined],
    ])
    mock.resetHistory()

    await dispatch('setFilterValue', { widgetId: 5, value: ['Closed'] })
    expect(sent()).toEqual([[21, { 5: ['Closed'] }]])

    await dispatch('setFilterValue', { widgetId: 5, value: ['Closed'] })
    expect(sent()).toHaveLength(1)

    await dispatch('clearFilters')
    expect(values()).toEqual({})
    expect(sent()[1]).toEqual([21, undefined])
  })

  test('a late answer does not replace the last one', async () => {
    await open()
    const answers = []
    // The first matching handler answers, so the general one has to go.
    mock.reset()
    mock
      .onPost('/dashboard/data-sources/21/dispatch/')
      .reply(() => new Promise((resolve) => answers.push(resolve)))

    const first = dispatch('setFilterValue', { widgetId: 5, value: ['Open'] })
    const last = dispatch('setFilterValue', { widgetId: 5, value: ['Closed'] })
    await flushPromises()
    answers[1]([200, { results: ['last'] }])
    await last
    answers[0]([200, { results: ['first'] }])
    await first

    expect(data(21)).toEqual({ results: ['last'] })
  })

  test('a refused filter leaves no data and says why there is none', async () => {
    await open()
    mock.reset()
    mock.onPost('/dashboard/data-sources/21/dispatch/').reply(400, {
      error: 'ERROR_DASHBOARD_FILTER_NOT_APPLIED',
      detail: '',
    })
    await dispatch('setFilterValue', { widgetId: 5, value: ['Open'] })
    expect(data(21)).toEqual({ _error: true, _filterNotApplied: true })
  })

  test('a widget the filter cannot change is read again as well', async () => {
    widgets[2] = filterWidget({
      link_state: {
        widget_ids: [1],
        unavailable_widget_ids: [2],
        options: [{ value: 'Open' }],
      },
    })
    await open()
    mock.resetHistory()
    await dispatch('setFilterValue', { widgetId: 5, value: ['Open'] })
    expect(sent().map(([id]) => id)).toEqual([21, 22])
    mock.resetHistory()
    await dispatch('clearFilters')
    expect(sent()).toEqual([
      [21, undefined],
      [22, undefined],
    ])
  })

  test('a filter that can change nothing takes no value from the address', async () => {
    widgets[2] = filterWidget({
      filter_type: 'text',
      operator: 'contains',
      link_state: { widget_ids: [], unavailable_widget_ids: [1], options: [] },
    })
    await open({ filter_5: 'ab' })
    expect(values()).toEqual({})
    expect(sent()[0]).toEqual([21, undefined])
  })

  test('deleting a filter in use shows everything again', async () => {
    await open({ filter_5: 'Open' })
    mock.resetHistory()
    await dispatch('handleWidgetDeleted', 5)
    expect(sent()).toEqual([[21, undefined]])
  })

  test('an edit that moves a filter in use reloads both widgets', async () => {
    await open({ filter_5: 'Open' })
    mock.resetHistory()
    await dispatch(
      'handleWidgetUpdated',
      filterWidget({
        targets: [{ widget_id: 2, field_id: 11 }],
        link_state: { widget_ids: [2], options: [{ value: 'Open' }] },
      })
    )
    expect(sent().map(([id]) => id)).toEqual([21, 22])

    mock.resetHistory()
    await dispatch('handleWidgetUpdated', { id: 5, title: 'State' })
    expect(sent()).toEqual([])
  })

  test('a saved comparison is applied to the value in use', async () => {
    vi.useFakeTimers()
    try {
      widgets = [
        list(1, 21),
        filterWidget({ filter_type: 'text', operator: 'contains' }),
      ]
      mock.onGet('/dashboard/9/data-sources/').reply(200, [source(21)])
      mock
        .onPatch('/dashboard/widgets/5/')
        .reply(200, filterWidget({ filter_type: 'text', operator: 'is' }))
      await dispatch('fetchInitial', {
        dashboardId: 9,
        filterQuery: { filter_5: 'ab' },
      })
      await vi.advanceTimersByTimeAsync(10)
      mock.resetHistory()

      const saved = dispatch('updateWidget', {
        widgetId: 5,
        values: { operator: 'is' },
        originalValues: { operator: 'contains' },
      })
      expect(sent()).toEqual([])
      await vi.advanceTimersByTimeAsync(1010)
      await saved
      await vi.advanceTimersByTimeAsync(10)
      expect(sent()).toEqual([[21, { 5: 'ab' }]])
    } finally {
      vi.useRealTimers()
    }
  })

  test('another table under a widget refreshes the links', async () => {
    await open()
    widgets = [
      list(1, 21),
      filterWidget({ link_state: { widget_ids: [], options: [] } }),
    ]
    await dispatch('handleDataSourceUpdated', source(21, 4))
    const widget = store.getters['dashboardApplication/getWidgetById'](5)
    expect(widget.link_state.widget_ids).toEqual([])
  })

  test('a widget that an undo brought back appears with its data', async () => {
    await open()
    await dispatch('handleWidgetDeleted', 1)
    await dispatch('handleWidgetCreated', list(1, 21))
    expect(
      store.getters['dashboardApplication/getWidgets'].map((w) => w.id)
    ).toEqual([1, 2, 5])
    expect(data(21)).toEqual({ results: [] })
  })

  test('the public page sends the values with the link', async () => {
    mock.onGet('/arabase/public/dashboard/abc/').reply(200, {
      dashboard: { id: 9, name: 'Sales' },
      widgets: [list(1, 21), filterWidget({ targets: undefined })],
      data_sources: [source(21)],
    })
    mock
      .onPost('/arabase/public/dashboard/abc/dispatch/21/')
      .reply(200, { results: [1] })
    await store.dispatch('public/dashboardApplication/fetchInitial', {
      slug: 'abc',
      filterQuery: { filter_5: ['Open', 'Closed'] },
    })
    expect(JSON.parse(mock.history.post[0].data).filters).toEqual({
      5: ['Open', 'Closed'],
    })
    store.commit('public/dashboardApplication/RESET')
  })

  test('My dashboards sends the values too', async () => {
    mock.onGet('/arabase/my-dashboards/4/content/').reply(200, {
      dashboard: { id: 9, name: 'Sales' },
      widgets: [list(1, 21), filterWidget()],
      data_sources: [source(21)],
    })
    await store.dispatch('saved/dashboardApplication/fetchInitial', {
      savedDashboardId: 4,
      filterQuery: { filter_5: 'Open' },
    })
    expect(mock.history.post[0].url).toBe(
      '/arabase/my-dashboards/4/dispatch/21/'
    )
    expect(JSON.parse(mock.history.post[0].data).filters).toEqual({
      5: ['Open'],
    })
    store.commit('saved/dashboardApplication/RESET')
  })
})
