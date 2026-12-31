import { mount, flushPromises } from '@vue/test-utils'
import RunSteps from '@jadawel/modules/arabase/automation/components/RunSteps'
import NodeHistory from '@jadawel/modules/automation/components/workflow/sidePanels/NodeHistory'

const STEPS_URL = 'automation/workflow_histories/11/node_histories/'

const run = (extra = {}) => ({
  id: 11,
  status: 'success',
  message: '',
  node_history_count: 5,
  is_waiting: false,
  completed_on: '2026-09-15T10:00:00Z',
  ...extra,
})

const step = (id, extra = {}) => ({
  id,
  node: id,
  node_type: 'test',
  node_label: `Step ${id}`,
  status: 'success',
  attempt: 1,
  parent_node_id: null,
  iteration: 0,
  message: '',
  result: {},
  ...extra,
})

describe('the steps of a run', () => {
  let wrapper = null
  let get = null

  const translate = (key, values) =>
    values ? `${key} ${JSON.stringify(values)}` : key

  const mountWith = (component, props, stubs = {}, type = 'test') => {
    const nodeType = {
      name: 'Test',
      iconClass: '',
      serviceType: {},
      getType: () => type,
    }
    const nuxtApp = {
      $client: { get },
      $i18n: { t: translate },
      $registry: { get: () => nodeType },
    }
    wrapper = mount(component, {
      props,
      global: {
        plugins: [{ install: (app) => (app.$nuxt = nuxtApp) }],
        mocks: { $t: translate },
        stubs: {
          Icon: true,
          Badge: true,
          Context: { template: '<div><slot /></div>' },
          Button: {
            props: ['loading'],
            template: '<button><slot /></button>',
          },
          ...stubs,
        },
      },
    })
    return wrapper
  }

  const mountRun = (item) =>
    mountWith(
      RunSteps,
      { run: item },
      {
        NodeHistory: {
          props: ['entry'],
          template: '<p class="step">{{ entry.key }}</p>',
        },
      }
    )

  const page = (count, ...results) => ({ data: { count, results } })
  const shown = () => wrapper.findAll('.step').map((item) => item.text())

  beforeEach(() => {
    get = vi.fn()
  })

  afterEach(() => wrapper?.unmount())

  test('loads the first page when the run is opened, and more on request', async () => {
    get
      .mockResolvedValueOnce(page(3, step(1), step(2)))
      .mockResolvedValueOnce(page(3, step(3)))
    mountRun(run())
    expect(wrapper.find('.loading').exists()).toBe(true)
    await flushPromises()

    expect(get).toHaveBeenCalledWith(STEPS_URL, { params: { page: 1 } })
    expect(shown()).toEqual(['1', '2'])
    expect(wrapper.find('.run-steps__more').text()).toContain(
      'automationRun.stepsShown {"shown":2,"total":3}'
    )

    await wrapper.find('.run-steps__link').trigger('click')
    await flushPromises()

    expect(get).toHaveBeenLastCalledWith(STEPS_URL, { params: { page: 2 } })
    expect(shown()).toEqual(['1', '2', '3'])
    expect(wrapper.find('.run-steps__more').exists()).toBe(false)
  })

  test('says why the run failed when not all of its steps are shown', async () => {
    get.mockResolvedValue(page(2, step(1)))
    mountRun(run({ status: 'error', message: 'It went back too often.' }))
    await flushPromises()
    expect(wrapper.text()).toContain('It went back too often.')
    wrapper.unmount()

    get.mockResolvedValue(page(1, step(1, { status: 'error' })))
    mountRun(run({ status: 'error', message: 'The step says it too.' }))
    await flushPromises()
    expect(wrapper.text()).not.toContain('The step says it too.')
    wrapper.unmount()

    get.mockResolvedValue(page(0))
    mountRun(run({ status: 'disabled', message: 'Too many errors.' }))
    await flushPromises()
    expect(wrapper.text()).toContain('Too many errors.')
  })

  test('loads the shown pages again when the run changed', async () => {
    get.mockResolvedValue(page(1, step(1, { status: 'waiting' })))
    mountRun(run({ status: 'started', is_waiting: true }))
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(1)

    await wrapper.setProps({ run: run() })
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(2)

    // The list was loaded again because of another run.
    await wrapper.setProps({ run: run() })
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(2)
  })

  test('a late answer does not replace a newer one', async () => {
    let answer = null
    get
      .mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
      .mockResolvedValueOnce(page(2, step(1), step(2)))
    mountRun(run({ status: 'started' }))
    await wrapper.setProps({ run: run() })
    await flushPromises()
    answer(page(1, step(1)))
    await flushPromises()
    expect(shown()).toEqual(['1', '2'])
  })

  test('can try again when the steps could not be loaded', async () => {
    get
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(page(1, step(1)))
    mountRun(run())
    await flushPromises()
    expect(wrapper.text()).toContain('automationRun.stepsFailed')
    await wrapper.find('.run-steps__link').trigger('click')
    await flushPromises()
    expect(shown()).toEqual(['1'])
    expect(wrapper.text()).not.toContain('automationRun.stepsFailed')
  })

  test('a step without a label has the name it has in the editor', () => {
    const entry = { tries: [step(1, { node_label: '' })], iterations: [] }
    mountWith(NodeHistory, { entry }, {}, 'local_jadawel_aggregate_rows')

    expect(wrapper.text()).toContain(
      'automationSteps.types.local_jadawel_aggregate_rows.name'
    )
  })

  test('the result of a step is loaded when it is opened', async () => {
    const show = vi.fn()
    get.mockResolvedValue({ data: { result: { text: 'Large' } } })
    mountWith(
      NodeHistory,
      {
        entry: {
          key: 1,
          nodeId: 1,
          iterations: [],
          tries: [step(1, { result: { edge: { label: 'Yes' } } })],
        },
      },
      {
        SampleDataModal: {
          props: ['sampleData'],
          methods: { show },
          template: '<pre>{{ sampleData }}</pre>',
        },
      }
    )
    expect(wrapper.text()).toContain('Step 1 (Yes)')
    expect(get).not.toHaveBeenCalled()

    await wrapper.find('button').trigger('click')
    await flushPromises()

    expect(get).toHaveBeenCalledWith('automation/node_histories/1/result/')
    expect(show).toHaveBeenCalledTimes(1)
    expect(wrapper.find('pre').text()).toContain('Large')
  })
})
