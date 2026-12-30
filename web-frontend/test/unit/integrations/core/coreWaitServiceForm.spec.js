import { flushPromises } from '@vue/test-utils'
import { TestApp } from '@jadawel/test/helpers/testApp'
import CoreWaitServiceForm from '@jadawel/modules/integrations/core/components/services/CoreWaitServiceForm'

const FormulaInput = {
  props: ['modelValue', 'placeholder'],
  emits: ['input'],
  template: '<div class="formula-stub">{{ placeholder }}</div>',
}

describe('the wait step', () => {
  let testApp

  beforeAll(() => {
    testApp = new TestApp()
  })

  afterEach(() => testApp.afterEach())

  test('the form emits the number of seconds and shows an example', async () => {
    const seconds = { formula: '60', mode: 'simple', version: '0.1' }
    const wrapper = await testApp.mount(CoreWaitServiceForm, {
      props: { defaultValues: { seconds } },
      global: { provide: { formulaComponent: FormulaInput } },
    })
    const input = wrapper.findComponent(FormulaInput)
    expect(input.text()).toBe('3600')

    input.vm.$emit('input', { ...seconds, formula: '90' })
    await flushPromises()

    const emitted = wrapper.emitted('values-changed')
    expect(emitted.at(-1)[0].seconds.formula).toBe('90')
  })

  test('it needs setting up until it has a number of seconds', () => {
    const type = testApp._app.$registry.get('service', 'wait')

    expect(type.isInError({ service: { seconds: { formula: '' } } })).toBe(true)
    expect(type.isInError({ service: { seconds: { formula: '60' } } })).toBe(
      false
    )
  })
})
