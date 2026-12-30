import { TestApp } from '@jadawel/test/helpers/testApp'
import NodeErrorHandlingForm from '@jadawel/modules/automation/components/form/NodeErrorHandlingForm'

const FormulaInput = {
  props: ['modelValue', 'dataProvidersAllowed', 'enabledModes'],
  template: '<div class="formula-stub"></div>',
}

describe('NodeErrorHandlingForm', () => {
  let testApp

  beforeAll(() => {
    testApp = new TestApp()
  })

  afterEach(() => testApp.afterEach())

  const mountForm = (node = {}, props = {}) =>
    testApp.mount(NodeErrorHandlingForm, {
      props: {
        node: {
          id: 1,
          type: 'http_request',
          on_failure: 'stop',
          max_retries: 2,
          retry_condition: { formula: '', mode: 'simple', version: '0.1' },
          ...node,
        },
        ...props,
      },
      global: { provide: { formulaComponent: FormulaInput } },
    })

  const emitted = (wrapper) =>
    (wrapper.emitted('values-changed') || []).map(([values]) => values)

  test('the retry settings only show when the step is retried', async () => {
    const wrapper = await mountForm()
    expect(wrapper.find('input').exists()).toBe(false)

    await wrapper.findAll('.segment-control__button')[1].trigger('click')

    expect(emitted(wrapper)).toEqual([{ on_failure: 'retry' }])
    expect(wrapper.find('input').element.value).toBe('2')
  })

  test('a step that must not be repeated has no condition', async () => {
    const conditions = async (type) =>
      (await mountForm({ type, on_failure: 'retry' })).findAll('.formula-stub')

    expect(await conditions('http_request')).toHaveLength(1)
    expect(await conditions('start_workflow')).toHaveLength(0)
  })

  test('a number of retries outside the limits is not saved', async () => {
    const wrapper = await mountForm({ on_failure: 'retry' })
    const input = wrapper.find('input')

    for (const value of ['0', '6', '']) {
      await input.setValue(value)
    }
    expect(emitted(wrapper)).toEqual([])
    expect(wrapper.find('.form-input--error').exists()).toBe(true)

    await input.setValue('5')
    expect(emitted(wrapper)).toEqual([{ max_retries: 5 }])
  })

  test('the condition can read the result of the step, in advanced mode only', async () => {
    const wrapper = await mountForm({ on_failure: 'retry' })
    const formula = wrapper.findComponent(FormulaInput)

    expect(formula.props('dataProvidersAllowed')).toContain('current_node')
    expect(formula.props('enabledModes')).toEqual(['advanced'])
    expect(formula.props('modelValue').mode).toBe('advanced')
  })

  test('nothing changes when it is read only', async () => {
    const wrapper = await mountForm({}, { readOnly: true })
    await wrapper.findAll('.segment-control__button')[1].trigger('click')
    expect(emitted(wrapper)).toEqual([])
  })
})
