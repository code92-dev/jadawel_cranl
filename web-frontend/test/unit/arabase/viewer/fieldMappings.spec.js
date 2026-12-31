import { flushPromises, mount } from '@vue/test-utils'
import { h } from 'vue'

import FieldMappingsForm from '@jadawel/modules/integrations/localJadawel/components/services/FieldMappingsForm'
import { viewerHasPermission } from '@jadawel/test/unit/arabase/viewer/viewerPermissions'
import { TestApp } from '@jadawel/test/helpers/testApp'

/** The values that a step or an action writes to a row, for each role. */
describe('What a step writes to a row', () => {
  let testApp = null
  beforeEach(() => {
    testApp = new TestApp()
  })
  afterEach(() => testApp.afterEach())

  const FormulaInput = {
    props: ['modelValue', 'disabled'],
    render() {
      return h('input', {
        value: this.modelValue?.formula,
        disabled: this.disabled,
      })
    },
  }
  const field = (id, name) => ({ id, name, type: 'text' })

  const mountForm = async (hasPermission) => {
    const { $registry } = useNuxtApp()
    const wrapper = mount(FieldMappingsForm, {
      props: {
        fields: [field(1, 'Name'), field(2, 'Notes'), field(3, 'City')],
        modelValue: [
          { field_id: 1, enabled: true, value: { formula: "'Sara'" } },
          { field_id: 2, enabled: false, value: { formula: "'off'" } },
          // Not in the table any more.
          { field_id: 9, enabled: true, value: { formula: "'gone'" } },
        ],
      },
      global: {
        provide: {
          workspace: { id: 1 },
          formulaComponent: FormulaInput,
          dataProvidersAllowed: [],
        },
        mocks: { $hasPermission: hasPermission, $registry, $t: (key) => key },
        stubs: {
          FormGroup: {
            props: ['label'],
            template:
              '<div class="field">{{ label }}<slot /><slot name="after-input" /></div>',
          },
          InViewport: { template: '<div><slot /></div>' },
          FieldMappingContext: true,
          ButtonIcon: { template: '<button class="options" />' },
          Button: { template: '<button class="enable" />' },
        },
      },
    })
    await flushPromises()
    return wrapper
  }

  const inputs = (wrapper) =>
    wrapper
      .findAll('input')
      .map(({ element }) => [element.value, element.disabled])

  test('a member changes the value of every field', async () => {
    const wrapper = await mountForm(() => true)
    expect(wrapper.findAll('.field').map((f) => f.text())).toEqual([
      'Name',
      'Notes',
      'City',
    ])
    expect(inputs(wrapper)).toEqual([["'Sara'", false]])
    expect(wrapper.findAll('.options')).toHaveLength(1)
    expect(wrapper.findAll('.enable')).toHaveLength(2)
  })

  test('a viewer sees the values that are written, and changes nothing', async () => {
    const wrapper = await mountForm(viewerHasPermission)
    expect(wrapper.findAll('.field').map((f) => f.text())).toEqual(['Name'])
    expect(inputs(wrapper)).toEqual([["'Sara'", true]])
    expect(wrapper.find('button').exists()).toBe(false)
  })
})
