import { TestApp } from '@jadawel/test/helpers/testApp'
import LocalJadawelManyRowsServiceForm from '@jadawel/modules/integrations/localJadawel/components/services/LocalJadawelManyRowsServiceForm'

const FormulaInput = {
  name: 'FormulaInput',
  props: ['modelValue', 'value'],
  emits: ['input', 'update:modelValue'],
  template: '<div class="formula-stub"></div>',
}

const automation = { id: 1, type: 'automation', workspace: { id: 1 } }

describe('the steps that save many rows', () => {
  let testApp

  beforeEach(() => {
    testApp = new TestApp()
    testApp.store.commit('application/SET_ITEMS', [
      { ...automation, integrations: [] },
    ])
  })

  afterEach(() => testApp.afterEach())

  const serviceType = (type) => testApp._app.$registry.get('service', type)

  const mount = (type) => {
    const application = testApp.store.getters['application/getAll'][0]
    return testApp.mount(LocalJadawelManyRowsServiceForm, {
      props: {
        application,
        serviceType: serviceType(type),
        defaultValues: { integration_id: null, table_id: 5, rows: {} },
      },
      global: {
        provide: {
          formulaComponent: FormulaInput,
          applicationContext: { application },
        },
        // The texts aren't loaded in a test, so show what they are given.
        mocks: {
          $t: (key, values = {}) => [key, ...Object.values(values)].join(),
        },
        stubs: { IntegrationDropdown: true },
      },
    })
  }

  test.each([
    ['local_jadawel_create_rows', '[{"Name": "Sara"}'],
    ['local_jadawel_update_rows', '[{"id": 1, "Name": "Sara"}'],
  ])('%s says how to write the rows', async (type, example) => {
    const wrapper = await mount(type)
    const helper = wrapper.find('.control__helper-text').text()

    expect(helper).toContain(example)
    expect(helper).toContain('200')
  })

  test('it passes on the rows and what the table picker changes', async () => {
    const wrapper = await mount('local_jadawel_create_rows')
    wrapper
      .findComponent({ name: 'InjectedFormulaInput' })
      .vm.$emit('update:modelValue', { formula: "'[]'" })
    await wrapper.vm.$nextTick()
    wrapper
      .findComponent({ name: 'LocalJadawelServiceForm' })
      .vm.$emit('values-changed', { table_id: 6 })

    const changes = wrapper.emitted('values-changed').map(([values]) => values)
    expect(Object.assign({}, ...changes)).toEqual({
      integration_id: null,
      table_id: 6,
      rows: { formula: "'[]'" },
    })
  })

  test.each(['local_jadawel_create_rows', 'local_jadawel_update_rows'])(
    '%s needs a table and rows, and has no retry condition',
    (type) => {
      const isInError = (service) => serviceType(type).isInError({ service })

      expect(isInError({ table_id: null, rows: { formula: "'[]'" } })).toBe(
        true
      )
      expect(isInError({ table_id: 1, rows: { formula: '' } })).toBe(true)
      expect(isInError({ table_id: 1, rows: { formula: "'[]'" } })).toBe(false)
      expect(serviceType(type).returnsList).toBe(true)
      const nodeType = testApp._app.$registry.get('node', type)
      expect(nodeType.supportsRetryCondition).toBe(false)
    }
  )
})
