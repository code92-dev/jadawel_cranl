import { mountSuspended } from '@nuxt/test-utils/runtime'
import flushPromises from 'flush-promises'

import DashboardCanvasToolbar from '@jadawel/modules/arabase/dashboard/components/DashboardCanvasToolbar'
import FilterDayInput from '@jadawel/modules/arabase/dashboard/components/widget/FilterDayInput'
import FilterWidget from '@jadawel/modules/arabase/dashboard/components/widget/FilterWidget'
import FilterWidgetSettings from '@jadawel/modules/arabase/dashboard/components/widget/FilterWidgetSettings'
import WidgetFrame from '@jadawel/modules/arabase/dashboard/components/widget/WidgetFrame'

const dashboard = { id: 9, workspace: { id: 1 } }

const widget = (values = {}) => ({
  id: 5,
  type: 'filter',
  title: 'Status',
  description: '',
  dashboard_id: 9,
  order: '3',
  filter_type: 'choice',
  operator: 'any_of',
  date_format: 'EU',
  targets: [{ widget_id: 1, field_id: 11 }],
  link_state: {
    widget_ids: [1],
    options: [{ value: 'Open', color: 'blue' }, { value: 'Closed' }],
  },
  ...values,
})

describe('FilterWidget', () => {
  let store = null

  const mountFilter = async (values, stored) => {
    store = {
      getters: {
        'dashboardApplication/isEditMode': false,
        'dashboardApplication/getFilterValues': stored ? { 5: stored } : {},
      },
      dispatch: vi.fn(),
    }
    return await mountSuspended(FilterWidget, {
      props: { dashboard, widget: widget(values) },
      global: { mocks: { $store: store } },
    })
  }
  const picked = () => store.dispatch.mock.calls.map(([, { value }]) => value)

  test('offers the options of the linked fields', async () => {
    const wrapper = await mountFilter()
    const items = wrapper.findAll('.select__item-name-text')
    expect(items.map((item) => item.text())).toEqual(['Open', 'Closed'])
    await wrapper.find('.select__item-link').trigger('click')
    expect(picked()).toEqual([['Open']])
    expect(wrapper.find('.widget-filter__clear').exists()).toBe(false)
  })

  test('a filter in use can be cleared', async () => {
    const wrapper = await mountFilter({}, ['Open'])
    await wrapper.find('.widget-filter__clear').trigger('click')
    expect(picked()).toEqual([null])
  })

  test('without links it cannot be used', async () => {
    const wrapper = await mountFilter({
      filter_type: 'text',
      operator: 'contains',
      link_state: { widget_ids: [], options: [] },
    })
    expect(wrapper.find('input').attributes('disabled')).toBeDefined()
    const title = () =>
      wrapper.find('.widget-filter__control').attributes('title')
    expect(title()).toBe('filterWidget.notLinked')
    await wrapper.setProps({
      widget: widget({
        link_state: {
          widget_ids: [],
          unavailable_widget_ids: [1],
          options: [],
        },
      }),
    })
    expect(title()).toBe('filterWidget.unavailable')
  })

  test('a number is used once it can be read', async () => {
    const wrapper = await mountFilter({
      filter_type: 'number',
      operator: 'between',
    })
    const [from, to] = wrapper.findAll('input')
    await from.setValue('abc')
    await from.trigger('blur')
    expect(picked()).toEqual([])
    expect(wrapper.find('.widget-filter__error').text()).toBe(
      'filterWidget.errors.number'
    )

    await from.setValue('١٠')
    await to.setValue('5')
    await to.trigger('blur')
    expect(wrapper.find('.widget-filter__error').text()).toBe(
      'filterWidget.errors.order'
    )
    await to.setValue('1,000')
    await to.trigger('blur')
    expect(picked()).toEqual([{ from: '10', to: '1000' }])
    expect(wrapper.find('.widget-filter__error').exists()).toBe(false)
    expect(to.element.value).toBe('1,000')
  })

  test('a day is written in the filter’s format', async () => {
    const wrapper = await mountFilter(
      { filter_type: 'date', operator: 'is' },
      '2026-02-05'
    )
    const input = wrapper.find('input')
    expect(input.element.value).toBe('05/02/2026')
    await input.setValue('06/02/2026')
    expect(picked()).toEqual(['2026-02-06'])
  })

  test('a picked day is the day that was clicked', async () => {
    const wrapper = await mountSuspended(FilterDayInput, {
      props: { modelValue: null, dateFormat: 'US', label: 'Day' },
    })
    wrapper.vm.pick(new Date(2026, 1, 5))
    expect(wrapper.emitted('update:modelValue')).toEqual([['2026-02-05']])
  })
})

describe('WidgetFrame with a filter that is not applied', () => {
  test('says so instead of showing data or blaming the settings', async () => {
    const wrapper = await mountSuspended(WidgetFrame, {
      props: {
        widget: { title: 'Total' },
        misconfigured: true,
        misconfiguredMessage: 'Fix it',
        filterNotApplied: true,
      },
      slots: { default: () => '60' },
    })
    expect(wrapper.text()).toContain('widgetFrame.filterNotApplied')
    expect(wrapper.text()).not.toContain('60')
    expect(wrapper.text()).not.toContain('Fix it')
    expect(wrapper.text()).not.toContain('widget.fixConfiguration')
  })
})

describe('DashboardCanvasToolbar with filters', () => {
  test('the values are kept in the address and can be cleared', async () => {
    const getters = reactive({
      'dashboardApplication/isEditMode': false,
      'dashboardApplication/isEmpty': false,
      'dashboardApplication/isLoading': false,
      'dashboardApplication/getDashboardId': 9,
      'dashboardApplication/getWidgets': [],
      'dashboardApplication/getFilterValues': {},
    })
    const dispatch = vi.fn()
    const replace = vi.fn()
    const wrapper = await mountSuspended(DashboardCanvasToolbar, {
      props: { dashboard },
      route: '/?a=1',
      global: {
        mocks: {
          $store: { getters, dispatch },
          $router: { replace },
        },
      },
    })
    expect(wrapper.find('.dashboard-toolbar__clear-filters').exists()).toBe(
      false
    )

    getters['dashboardApplication/getFilterValues'] = { 5: ['Open'] }
    await flushPromises()
    expect(replace).toHaveBeenCalledWith({
      query: { a: '1', filter_5: ['Open'] },
      hash: '',
    })
    await wrapper.find('.dashboard-toolbar__clear-filters').trigger('click')
    expect(dispatch).toHaveBeenCalledWith('dashboardApplication/clearFilters')
  })
})

describe('FilterWidgetSettings', () => {
  const lists = [1, 2, 3].map((id) => ({
    id,
    type: 'records_list',
    title: `List ${id}`,
    data_source_id: 20 + id,
  }))
  const fields = [
    { id: 11, type: 'single_select', name: 'Status' },
    { id: 12, type: 'text', name: 'Name' },
  ]

  const mountSettings = async (values = {}) => {
    const dispatch = vi.fn().mockResolvedValue()
    const get = vi.fn().mockResolvedValue({ data: fields })
    const wrapper = await mountSuspended(FilterWidgetSettings, {
      props: { dashboard, widget: widget(values) },
      global: {
        mocks: {
          $client: { get },
          $registry: {
            get: () => ({ name: 'List', getIconClass: () => 'icon' }),
          },
          $store: {
            dispatch,
            getters: {
              'dashboardApplication/getWidgets': [
                ...lists,
                { id: 4, type: 'text', title: 'Words' },
              ],
              // The third widget has no table yet.
              'dashboardApplication/getDataSourceById': (id) => ({
                id,
                table_id: id === 23 ? null : 3,
              }),
              'dashboardApplication/getIntegrations': [
                {
                  context_data: {
                    databases: [{ tables: [{ id: 3, name: 'Orders' }] }],
                  },
                },
              ],
            },
          },
        },
      },
    })
    await flushPromises()
    return { wrapper, dispatch, get }
  }

  test('lists each widget with the fields this type can read', async () => {
    const { wrapper, get } = await mountSettings()
    expect(get).toHaveBeenCalledTimes(1)
    expect(wrapper.vm.rows.map((row) => row.widget.id)).toEqual([1, 2, 3])
    expect(wrapper.vm.rows[0].fields.map((field) => field.id)).toEqual([11])
    expect(wrapper.vm.rows.map((row) => row.broken)).toEqual([
      false,
      false,
      false,
    ])
    expect(wrapper.text()).toContain('filterWidgetSettings.noTable')
    expect(wrapper.text()).toContain('filterWidgetSettings.unsupported')
    expect(wrapper.text()).toContain('filterWidgetSettings.privacy')
  })

  test('one click links the other widgets on the table', async () => {
    const { wrapper, dispatch } = await mountSettings()
    wrapper.vm.spread()
    expect(dispatch.mock.calls[0][1].values).toEqual({
      targets: [
        { widget_id: 1, field_id: 11 },
        { widget_id: 2, field_id: 11 },
      ],
    })
  })

  test('a link that no longer works is marked, not removed', async () => {
    const { wrapper, dispatch } = await mountSettings({
      targets: [{ widget_id: 1, field_id: 99 }],
      link_state: { widget_ids: [], options: [] },
    })
    expect(wrapper.vm.rows[0].broken).toBe(true)
    expect(wrapper.text()).toContain('filterWidgetSettings.broken')
    expect(dispatch).not.toHaveBeenCalled()
  })

  test('another type starts with its own comparison and no links', async () => {
    const { wrapper, dispatch } = await mountSettings()
    wrapper.vm.changeType('date')
    expect(dispatch.mock.calls[0][1].values).toEqual({
      filter_type: 'date',
      operator: 'between',
      targets: [],
    })
  })
})
