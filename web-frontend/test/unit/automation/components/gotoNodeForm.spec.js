import { flushPromises } from '@vue/test-utils'
import { TestApp } from '@jadawel/test/helpers/testApp'
import GotoNodeForm from '@jadawel/modules/automation/components/form/GotoNodeForm'
import { workflowReadiness } from '@jadawel/modules/arabase/automation/stepCatalog'

const FormulaInput = {
  props: ['modelValue', 'enabledModes'],
  emits: ['input'],
  template: '<div class="formula-stub">{{ enabledModes }}</div>',
}

const nodes = [
  { id: 1, type: 'periodic', service: { id: 11 } },
  { id: 2, type: 'http_request', label: 'Ask', service: { id: 12 } },
  { id: 3, type: 'iterator', label: 'Loop', service: { id: 13 } },
  { id: 4, type: 'wait', label: 'In the loop', service: { id: 14 } },
  { id: 5, type: 'goto', service: { id: 15, destination_service_id: 14 } },
  { id: 6, type: 'goto', service: { id: 16, destination_service_id: 12 } },
  { id: 7, type: 'wait', label: 'Last', service: { id: 17 } },
]

const workflow = {
  id: 1,
  nodes,
  nodeMap: Object.fromEntries(nodes.map((node) => [node.id, node])),
  graph: {
    0: 1,
    1: { next: { '': [2] } },
    2: { next: { '': [3] } },
    3: { children: [4], next: { '': [6] } },
    4: { next: { '': [5] } },
    5: {},
    6: { next: { '': [7] } },
    7: {},
  },
}

describe('the step that goes back to an earlier one', () => {
  let testApp

  beforeAll(() => {
    testApp = new TestApp()
  })

  afterEach(() => testApp.afterEach())

  const mount = (node) =>
    testApp.mount(GotoNodeForm, {
      props: { defaultValues: node.service },
      global: {
        provide: {
          formulaComponent: FormulaInput,
          applicationContext: { node, workflow, automation: {} },
        },
      },
    })

  test('it offers the earlier steps of the same loop only', async () => {
    const names = async (node) =>
      (await mount(node))
        .findAllComponents({ name: 'DropdownItem' })
        .map((item) => item.props('name'))

    expect(await names(nodes[4])).toEqual(['In the loop'])
    expect(await names(nodes[5])).toEqual(['Ask', 'Loop'])
  })

  test('the chosen step and an advanced condition are emitted', async () => {
    const wrapper = await mount(nodes[5])
    expect(wrapper.find('.formula-stub').text()).toContain('advanced')
    wrapper
      .findComponent({ name: 'Dropdown' })
      .vm.$emit('update:modelValue', 13)
    await flushPromises()

    expect(
      wrapper.emitted('values-changed').at(-1)[0].destination_service_id
    ).toBe(13)
  })

  test.each([
    [null, false],
    [12, false],
    [17, true],
    [99, true],
  ])('going back to service %s shows an error: %s', async (id, expected) => {
    const wrapper = await mount({
      ...nodes[5],
      service: { ...nodes[5].service, destination_service_id: id },
    })

    expect(wrapper.find('.control__messages--error').exists()).toBe(expected)
  })

  test('it needs setting up without a step it can go back to', () => {
    const { $registry } = testApp._app
    const next = (destinationId) => {
      const copy = nodes.map((node) =>
        node.id === 6
          ? {
              ...node,
              service: {
                ...node.service,
                destination_service_id: destinationId,
              },
            }
          : node
      )
      const readiness = workflowReadiness(
        {
          ...workflow,
          nodeMap: Object.fromEntries(copy.map((node) => [node.id, node])),
        },
        $registry
      )
      return readiness.steps.find(({ node }) => node.id === 6).needsSetup
    }

    expect(next(12)).toBe(false)
    expect(next(null)).toBe(true)
    // In the loop, after this step, and deleted.
    expect(next(14)).toBe(true)
    expect(next(17)).toBe(true)
    expect(next(99)).toBe(true)
  })
})
