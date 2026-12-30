import { expect } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { registerRealtimeEvents } from '@jadawel/modules/builder/realtime'
import { populatePage } from '@jadawel/modules/builder/store/page'
import { getTrashEntryName } from '@jadawel/modules/core/utils/trash'
import { navigationPageMissing } from '@jadawel/modules/builder/utils/params'

const heading = (id, values = {}) => ({
  id,
  type: 'heading',
  order: `${id}.00000000000000000000`,
  page_id: 1,
  parent_element_id: null,
  place_in_container: null,
  value: { formula: "'a'", mode: 'simple' },
  styles: {},
  ...values,
})

describe('builder changes that arrive through the live connection', () => {
  let store = null
  let registry = null
  let builder = null
  let page = null
  let shared = null
  let handlers = null

  const receive = (name, data) => handlers[name]({ store }, data)
  const ids = (p) => p.orderedElements.map(({ id }) => id)

  beforeEach(async () => {
    const { $store, $registry } = useNuxtApp()
    store = $store
    registry = $registry
    handlers = {}
    registerRealtimeEvents({
      registerEvent: (name, handler) => {
        handlers[name] = handler
      },
    })

    store.commit('application/ADD_ITEM', {
      id: 90,
      type: 'builder',
      name: 'App',
      order: 1,
      workspace: { id: 1 },
      theme: {},
      integrations: [],
      user_sources: [],
      pages: [],
      _: { selected: true, loading: false },
    })
    builder = store.getters['application/get'](90)
    builder.pages = [
      populatePage({
        id: 1,
        builder_id: 90,
        name: 'A',
        order: 1,
        shared: false,
      }),
      populatePage({
        id: 2,
        builder_id: 90,
        name: 'S',
        order: 0,
        shared: true,
      }),
    ]
    page = builder.pages[0]
    shared = builder.pages[1]
    await store.dispatch('page/selectById', { builder, pageId: 1 })
  })

  afterEach(async () => {
    await store.dispatch('page/unselect')
    store.commit('application/DELETE_ITEM', 90)
  })

  test('both the open page and the shared page can be undone', async () => {
    const scopes = () => store.getters['undoRedo/getCurrentScope']
    expect(scopes()).toMatchObject({ page: 1, shared_page: 2 })

    await store.dispatch('page/unselect')

    expect(scopes()).toMatchObject({ page: null, shared_page: null })
  })

  test('a page that comes back is not added twice', () => {
    receive('page_created', { page: { id: 1, builder_id: 90, name: 'New' } })

    expect(builder.pages.map(({ id }) => id)).toEqual([1, 2])
    expect(page.name).toBe('New')
  })

  test('restored elements come back together with their actions', () => {
    const event = {
      page_id: 1,
      elements: [
        heading(10, { type: 'simple_container' }),
        heading(11, { parent_element_id: 10 }),
      ],
      workflow_actions: [
        { id: 5, element_id: 11, event: 'click', type: 'notification' },
      ],
    }

    receive('elements_created', event)
    // The same event again must not duplicate anything.
    receive('elements_created', event)

    expect(ids(page)).toEqual([10, 11])
    expect(page.workflowActions.map(({ id }) => id)).toEqual([5])
  })

  test('a deleted container takes along what is inside', () => {
    receive('elements_created', {
      page_id: 1,
      elements: [
        heading(10, { type: 'simple_container' }),
        heading(11, { parent_element_id: 10 }),
      ],
    })

    receive('element_deleted', {
      page_id: 1,
      element_id: 10,
      element_ids: [11, 10],
    })
    // Already gone, for instance because this tab deleted it.
    receive('element_deleted', { page_id: 1, element_id: 10 })

    expect(page.elements).toEqual([])
  })

  test('an element is moved within its page', () => {
    receive('elements_created', {
      page_id: 1,
      elements: [
        heading(10, { type: 'simple_container' }),
        heading(11),
        heading(12),
      ],
    })

    receive('element_moved', {
      page_id: 1,
      source_page_id: 1,
      element_id: 12,
      elements: [heading(12, { parent_element_id: 10 })],
    })

    expect(ids(page)).toEqual([10, 12, 11])
  })

  test('an element is moved to another page with its children', async () => {
    receive('elements_created', {
      page_id: 1,
      elements: [
        heading(10, { type: 'simple_container' }),
        heading(11, { parent_element_id: 10 }),
      ],
    })
    await store.dispatch('element/select', {
      builder,
      element: page.elements[0],
    })

    receive('element_moved', {
      page_id: 2,
      source_page_id: 1,
      element_id: 10,
      elements: [
        heading(10, { type: 'simple_container', page_id: 2 }),
        heading(11, { parent_element_id: 10, page_id: 2 }),
      ],
    })

    expect(ids(page)).toEqual([])
    expect(ids(shared)).toEqual([10, 11])
    expect(store.getters['element/getSelected'](builder).page_id).toBe(2)
  })

  test('the forms are told when a value changed, not when it moved', () => {
    receive('elements_created', { page_id: 1, elements: [heading(10)] })
    const version = () => page.elements[0]._.realtimeVersion

    receive('element_updated', { element: heading(10) })
    receive('element_updated', { element: heading(10, { order: '3.0' }) })
    expect(version()).toBe(0)

    receive('element_updated', {
      element: heading(10, { value: { formula: "'b'", mode: 'simple' } }),
    })
    expect(version()).toBe(1)
  })

  test('the order of one element leaves the other actions alone', () => {
    page.workflowActions = [
      { id: 1, element_id: 10, order: 1 },
      { id: 2, element_id: 10, order: 2 },
      { id: 3, element_id: 11, order: 7 },
    ]

    store.dispatch('builderWorkflowAction/forceOrder', { page, order: [2, 1] })

    expect(page.workflowActions.map(({ order }) => order)).toEqual([2, 1, 7])
  })

  test('the order of actions arrives', () => {
    page.workflowActions = [
      { id: 1, element_id: 10, order: 1 },
      { id: 2, element_id: 10, order: 2 },
    ]

    receive('workflow_actions_reordered', {
      page_id: 1,
      element_id: 10,
      order: [2, 1],
    })

    expect(page.workflowActions.map(({ order }) => order)).toEqual([2, 1])
  })

  const dataSource = (id, values = {}) => ({
    id,
    name: `Source ${id}`,
    type: 'local_jadawel_list_rows',
    page_id: 1,
    order: `${id}.0`,
    ...values,
  })
  const sources = (p) => p.dataSources.map(({ id }) => id)

  test('a data source comes back where it was, and only once', () => {
    page.dataSources = [dataSource(1), dataSource(3)]
    const event = { data_source: dataSource(2), before_id: 3 }

    receive('data_source_created', event)
    receive('data_source_created', event)

    expect(sources(page)).toEqual([1, 2, 3])
  })

  test('a data source moves between the open page and the shared page', () => {
    page.dataSources = [dataSource(1), dataSource(2)]
    shared.dataSources = [
      dataSource(5, { page_id: 2, order: '1.0' }),
      dataSource(6, { page_id: 2, order: '4.0' }),
    ]

    receive('data_source_updated', {
      data_source: dataSource(1, { page_id: 2, order: '2.0' }),
    })
    expect(sources(page)).toEqual([2])
    expect(sources(shared)).toEqual([5, 1, 6])

    // To a page that isn't open.
    receive('data_source_updated', {
      data_source: dataSource(2, { page_id: 77 }),
    })
    expect(sources(page)).toEqual([])
  })

  test('an element keeps its link to a data source in the trash', async () => {
    const context = { builder, page, workspace: { id: 1 } }
    page.dataSources = [dataSource(1)]
    receive('elements_created', {
      page_id: 1,
      elements: [
        { ...heading(10, { type: 'record_selector' }), data_source_id: 1 },
      ],
    })
    const element = page.elements[0]
    const elementType = registry.get('element', 'record_selector')
    const refresh = registry.get('workflowAction', 'refresh_data_source')
    const missing = () => [
      elementType.getErrorMessage(element, context) ===
        elementType.$t('elementType.errorDataSourceMissing'),
      refresh.getErrorMessage({ data_source_id: 1 }, context) ===
        elementType.$t('workflowActionTypes.errorDataSourceMissing'),
    ]
    expect(missing()).toEqual([false, false])

    receive('data_source_deleted', { page_id: 1, data_source_id: 1 })
    await flushPromises()

    expect(element.data_source_id).toBe(1)
    expect(missing()).toEqual([true, true])

    receive('data_source_created', {
      data_source: dataSource(1),
      before_id: null,
    })
    expect(missing()).toEqual([false, false])
  })

  test('a link to a page in the trash counts as missing', () => {
    const pages = [{ id: 1 }]

    expect(navigationPageMissing({ navigate_to_page_id: 1 }, pages)).toBe(false)
    expect(navigationPageMissing({ navigate_to_page_id: 9 }, pages)).toBe(true)
    expect(navigationPageMissing({ navigate_to_page_id: null }, pages)).toBe(
      true
    )
  })

  test('elements in the trash are called what the user knows them by', () => {
    const name = (type, value) =>
      getTrashEntryName(registry, { trash_item_type: type, name: value })

    expect(name('builder_element', 'heading (12)')).toBe(
      `${registry.get('element', 'heading').name} (12)`
    )
    expect(name('builder_element', 'unknown_thing (12)')).toBe(
      'unknown_thing (12)'
    )
    expect(name('builder_page', 'heading (12)')).toBe('heading (12)')
  })
})
