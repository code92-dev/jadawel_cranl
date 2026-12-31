import { flushPromises } from '@vue/test-utils'
import { TestApp } from '@jadawel/test/helpers/testApp'
import StartWorkflowNodeForm from '@jadawel/modules/automation/components/form/StartWorkflowNodeForm'

const FormulaInput = {
  props: ['modelValue'],
  emits: ['input'],
  template: '<div class="formula-stub"></div>',
}

const automation = {
  id: 1,
  name: 'Mine',
  type: 'automation',
  order: 1,
  workspace: { id: 1 },
  workflows: [
    { id: 11, name: 'This one', order: 1, state: 'live' },
    { id: 12, name: 'Draft', order: 2, state: 'draft' },
  ],
}
const other = {
  ...automation,
  id: 2,
  name: 'Other',
  order: 2,
  workflows: [
    {
      id: 21,
      name: 'Shared',
      order: 1,
      state: 'live',
      published_trigger_type: 'periodic',
    },
    {
      id: 22,
      name: 'Row',
      order: 2,
      state: 'live',
      published_trigger_type: 'local_jadawel_rows_created',
    },
    {
      id: 23,
      name: 'Web',
      order: 3,
      state: 'live',
      published_trigger_type: 'http_trigger',
    },
    {
      id: 24,
      name: 'Paused',
      order: 4,
      state: 'paused',
      published_trigger_type: 'periodic',
    },
  ],
}
const elsewhere = {
  ...other,
  id: 3,
  workspace: { id: 2 },
  workflows: [{ id: 31, name: 'Elsewhere', order: 1, state: 'live' }],
}

describe('the step that starts another workflow', () => {
  let testApp

  beforeEach(() => {
    testApp = new TestApp()
    testApp.store.commit('application/SET_ITEMS', [
      other,
      automation,
      elsewhere,
      { id: 4, name: 'Database', type: 'database', workspace: { id: 1 } },
    ])
  })

  afterEach(() => testApp.afterEach())

  const mount = async (workflowId, trigger) => {
    if (workflowId) {
      testApp.mock
        .onGet(`automation/workflow/${workflowId}/nodes/`)
        .replyOnce(200, [{ id: 1, type: trigger }])
    }
    const wrapper = await testApp.mount(StartWorkflowNodeForm, {
      props: { defaultValues: { workflow_id: workflowId, payload: {} } },
      global: {
        provide: {
          formulaComponent: FormulaInput,
          applicationContext: {
            node: { id: 5, type: 'start_workflow' },
            automation,
            workflow: automation.workflows[0],
          },
        },
      },
    })
    await flushPromises()
    return wrapper
  }

  const state = (wrapper) => ({
    warning: wrapper.find('.alert').exists(),
    payload: wrapper.find('.formula-stub').exists(),
  })

  test('it offers the workflows of the workspace', async () => {
    const wrapper = await mount(null)
    const names = wrapper
      .findAllComponents({ name: 'DropdownItem' })
      .map((item) => item.props('name'))

    expect(names).toEqual([
      'This one',
      'Draft',
      'Shared',
      'Row',
      'Web',
      'Paused',
    ])
    expect(state(wrapper)).toEqual({ warning: false, payload: false })
  })

  test.each([
    // The version that runs counts for a workflow that is live.
    [23, 'periodic', { warning: false, payload: true }],
    [21, 'http_trigger', { warning: false, payload: false }],
    [22, 'http_trigger', { warning: true, payload: false }],
    [12, 'http_trigger', { warning: true, payload: true }],
    [12, 'local_jadawel_rows_created', { warning: true, payload: false }],
  ])('workflow %i that starts with %s', async (id, trigger, expected) => {
    expect(state(await mount(id, trigger))).toEqual(expected)
  })

  test.each([
    [null, false],
    [21, false],
    [12, false],
    [31, true],
    [99, true],
  ])('starting workflow %s shows an error: %s', async (id, expected) => {
    const wrapper = await mount(id, 'http_trigger')

    expect(wrapper.find('.control__messages--error').exists()).toBe(expected)
  })

  test('it needs setting up without a workflow that can be started', () => {
    const type = testApp._app.$registry.get('node', 'start_workflow')
    const isInError = (workflowId) =>
      type.isInError({
        service: { workflow_id: workflowId },
        workflow: automation.workflows[0],
      })

    expect(isInError(null)).toBe(true)
    expect(isInError(99)).toBe(true)
    expect(isInError(21)).toBe(false)
    expect(isInError(23)).toBe(false)
    // It starts with something else, it's a draft, and it's paused.
    expect(isInError(22)).toBe(true)
    expect(isInError(12)).toBe(true)
    expect(isInError(24)).toBe(true)
  })

  test('another workflow can be published later than this one', () => {
    const type = testApp._app.$registry.get('node', 'start_workflow')
    const canBePublished = (workflowId) =>
      type.canBePublished({
        service: { workflow_id: workflowId },
        workflow: automation.workflows[0],
      })

    expect(canBePublished(null)).toBe(false)
    expect(canBePublished(99)).toBe(false)
    expect(canBePublished(21)).toBe(true)
    expect(canBePublished(12)).toBe(true)
  })
})
