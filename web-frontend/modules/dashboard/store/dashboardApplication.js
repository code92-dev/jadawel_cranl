import { useNuxtApp } from '#app'
import WidgetService from '@jadawel/modules/dashboard/services/widget'
import DataSourceService from '@jadawel/modules/dashboard/services/dataSource'
import IntegrationService from '@jadawel/modules/core/services/integration'
import debounce from 'lodash/debounce'
import {
  affectedWidgetIds,
  dispatchBody,
  isFilterWidget,
  readAddress,
  usableValue,
} from '@jadawel/modules/arabase/dashboard/filters'

export const state = () => ({
  dashboardId: null,
  loading: false,
  editMode: false,
  selectedWidgetId: null,
  widgets: [],
  dataSources: [],
  integrations: [],
  // A cache for data that has been
  // returned as a result of dispatching
  // a data source. The keys are data source ids.
  data: {},
  // Jadawel fork: what this viewer picked in the filters, by widget id. Read it
  // through `getFilterValues`, which leaves out what no longer fits its filter.
  filterValues: {},
  // How often each data source was dispatched, to tell a late answer from the last.
  dispatchCounts: {},
})

let debouncedWidgetUpdate = null

/**
 * Jadawel fork: loads one data source's result for this store and its public and saved
 * variants. While somebody types in a filter several requests are on their way, and
 * they don't have to come back in order: only the last one may fill the widget.
 */
export const loadDataSource = async (
  { commit, state },
  dataSourceId,
  request
) => {
  commit('COUNT_DISPATCH', dataSourceId)
  const count = state.dispatchCounts[dataSourceId]
  commit('UPDATE_DATA', { dataSourceId, values: null })
  let values
  try {
    values = (await request()).data
  } catch (error) {
    values = { _error: true }
    if (error.response?.data?.error === 'ERROR_DASHBOARD_FILTER_NOT_APPLIED') {
      values._filterNotApplied = true
    }
  }
  if (state.dispatchCounts[dataSourceId] === count) {
    commit('UPDATE_DATA', { dataSourceId, values })
  }
}

export const mutations = {
  RESET(state) {
    state.dashboardId = null
    state.editMode = false
    state.selectedWidgetId = null
    state.widgets = []
    state.dataSources = []
    state.integrations = []
    state.data = {}
    state.filterValues = {}
  },
  SET_DASHBOARD_ID(state, dashboardId) {
    state.dashboardId = dashboardId
  },
  TOGGLE_EDIT_MODE(state) {
    state.editMode = !state.editMode
  },
  ADD_WIDGET(state, widget) {
    state.widgets.push(widget)
  },
  ADD_DATA_SOURCE(state, dataSource) {
    state.dataSources.push(dataSource)
  },
  UPDATE_DATA_SOURCE(state, { dataSourceId, values }) {
    const dataSource = state.dataSources.find(
      (dataSource) => dataSource.id === dataSourceId
    )
    Object.assign(dataSource, values)
  },
  UPDATE_DATA(state, { dataSourceId, values }) {
    if (state.data[dataSourceId] === undefined) {
      state.data[dataSourceId] = {}
    }
    state.data = {
      ...state.data,
      [dataSourceId]: { ...values },
    }
  },
  SET_FILTER_VALUES(state, values) {
    state.filterValues = values
  },
  COUNT_DISPATCH(state, dataSourceId) {
    state.dispatchCounts[dataSourceId] =
      (state.dispatchCounts[dataSourceId] || 0) + 1
  },
  ADD_INTEGRATION(state, integration) {
    state.integrations.push(integration)
  },
  SELECT_WIDGET(state, widgetId) {
    state.selectedWidgetId = widgetId
  },
  UPDATE_WIDGET(state, { widgetId, values }) {
    const widget = state.widgets.find((widget) => widget.id === widgetId)
    // In Vue 3, direct assignment works thanks to Proxy-based reactivity
    if (Array.isArray(values.series_config)) {
      widget.series_config = [...values.series_config]
    }
    Object.assign(widget, values)
  },
  DELETE_WIDGET(state, widgetId) {
    const index = state.widgets.findIndex((widget) => widget.id === widgetId)
    state.widgets.splice(index, 1)
  },
  SET_LOADING(state, value) {
    state.loading = value
  },
}

export const actions = {
  setLoading({ commit }, value) {
    commit('SET_LOADING', value)
  },
  reset({ commit }) {
    commit('RESET')
  },
  toggleEditMode({ commit }) {
    commit('TOGGLE_EDIT_MODE')
  },
  enterEditMode({ getters, commit }) {
    if (!getters.isEditMode) {
      commit('TOGGLE_EDIT_MODE')
    }
  },
  selectWidget({ commit }, widgetId) {
    commit('SELECT_WIDGET', widgetId)
  },
  updateWidget({ commit, dispatch }, { widgetId, values, originalValues }) {
    return new Promise((resolve, reject) => {
      const { $client } = this
      commit('UPDATE_WIDGET', { widgetId, values })

      let previousOriginalValues = originalValues
      let mergedValues = values
      // Callers await this action — the size picker closes on it — so a
      // superseded call has to settle with the outcome of the one that
      // replaced it. `cancel()` discards the closure holding its resolve and
      // reject, which left that promise pending for ever and the picker open.
      let settlers = [{ resolve, reject }]

      if (debouncedWidgetUpdate) {
        if (debouncedWidgetUpdate.widgetId === widgetId) {
          // Jadawel fork (grid board): a drag (`order`) followed within the
          // debounce window by a resize (`width`/`height`) must not drop the
          // first PATCH, so pending values for the same widget are merged
          // instead of replaced.
          debouncedWidgetUpdate.cancel()
          previousOriginalValues = debouncedWidgetUpdate.originalValues
          mergedValues = { ...debouncedWidgetUpdate.values, ...values }
          settlers = [...debouncedWidgetUpdate.settlers, ...settlers]
        } else {
          // Another widget's update is still pending; flush it now so that
          // change is not lost.
          debouncedWidgetUpdate.flush()
        }
      }

      const debounced = debounce(async () => {
        try {
          const { data } = await WidgetService($client).update(
            widgetId,
            mergedValues
          )
          // Refresh the local values from the response — e.g. the exact
          // `order` the backend computed after a drag.
          dispatch('applySavedWidget', {
            widgetId,
            values: data,
            before: previousOriginalValues,
          })
          settlers.forEach((settler) => settler.resolve())
        } catch (error) {
          commit('UPDATE_WIDGET', {
            widgetId,
            values: previousOriginalValues,
          })
          settlers.forEach((settler) => settler.reject(error))
        } finally {
          // Cleared however the request ended. Left pointing at a failed
          // update, the next change to the same widget merges the values the
          // server just rejected straight back into its PATCH.
          if (debouncedWidgetUpdate === debounced) {
            debouncedWidgetUpdate = null
          }
        }
      }, 1000)
      debounced.originalValues = previousOriginalValues
      debounced.values = mergedValues
      debounced.widgetId = widgetId
      debounced.settlers = settlers
      debouncedWidgetUpdate = debounced
      debounced()
    })
  },
  async handleWidgetUpdated({ dispatch }, widget) {
    await dispatch('applySavedWidget', { widgetId: widget.id, values: widget })
  },
  async updateDataSource(
    { commit, dispatch },
    { dataSourceId, values, widget }
  ) {
    const { $client, $registry } = this
    commit('UPDATE_DATA', { dataSourceId, values: null })
    const { data } = await DataSourceService($client).update(
      dataSourceId,
      values
    )
    if (widget) {
      const widgetType = $registry.get('dashboardWidget', widget.type)
      await widgetType.dataSourceUpdated(widget, data)
    }
    await dispatch('handleDataSourceUpdated', data)
  },
  async handleDataSourceUpdated({ commit, dispatch, getters }, dataSource) {
    // Jadawel fork: another table under a widget changes the filters linked to it.
    const tableId = getters.getDataSourceById(dataSource.id)?.table_id
    commit('UPDATE_DATA_SOURCE', {
      dataSourceId: dataSource.id,
      values: dataSource,
    })
    try {
      await dispatch('dispatchDataSource', dataSource.id)
    } catch (error) {
      commit('UPDATE_DATA', {
        dataSourceId: dataSource.id,
        values: { _error: true },
      })
    }
    if (tableId !== dataSource.table_id) {
      await dispatch('refreshFilterWidgets')
    }
  },
  async fetchInitial(
    { commit, dispatch },
    { dashboardId, forEditing, filterQuery }
  ) {
    const { $client } = this
    commit('RESET')
    commit('SET_DASHBOARD_ID', dashboardId)
    const { data } = await WidgetService($client).getAllWidgets(dashboardId)
    data.forEach((widget) => {
      commit('ADD_WIDGET', widget)
    })
    commit('SET_FILTER_VALUES', readAddress(data, filterQuery))
    await dispatch('setLoading', false)
    await dispatch('fetchNewDataSources', dashboardId)

    if (forEditing) {
      const { data: integrationsData } =
        await IntegrationService($client).fetchAll(dashboardId)
      integrationsData.forEach((integration) => {
        commit('ADD_INTEGRATION', integration)
      })
    }
  },
  async fetchNewDataSources({ commit, dispatch, getters }, dashboardId) {
    const { $client } = this
    const { data: dataSourcesData } =
      await DataSourceService($client).getAllDataSources(dashboardId)
    dataSourcesData.forEach(async (dataSource) => {
      if (!getters.getDataSourceById(dataSource.id)) {
        commit('ADD_DATA_SOURCE', dataSource)
        await dispatch('dispatchDataSource', dataSource.id)
      }
    })
  },
  async createWidget({ commit, dispatch }, { dashboard, widget }) {
    const { $client } = this
    const tempId = Date.now()
    commit('ADD_WIDGET', { id: tempId, ...widget })
    let widgetData
    try {
      const { data } = await WidgetService($client).create(dashboard.id, widget)
      widgetData = data
    } catch (error) {
      commit('DELETE_WIDGET', tempId)
      throw error
    }
    return await dispatch('handleNewWidgetCreated', {
      tempWidgetId: tempId,
      createdWidget: widgetData,
    })
  },
  async handleNewWidgetCreated(
    { commit, dispatch },
    { tempWidgetId, createdWidget }
  ) {
    commit('UPDATE_WIDGET', { widgetId: tempWidgetId, values: createdWidget })
    dispatch('selectWidget', createdWidget.id)
    await dispatch('fetchNewDataSources', createdWidget.dashboard_id)
  },
  async dispatchDataSource({ commit, state, getters }, dataSourceId) {
    const dataSource = getters.getDataSourceById(dataSourceId)
    const isGroupedAggregateWithoutSeries =
      dataSource?.type === 'local_jadawel_grouped_aggregate_rows' &&
      !dataSource.aggregation_series?.length

    // New widgets create their data source before the settings form has a table
    // and aggregation configured. Treat that state as a local configuration error
    // instead of sending a request that the API must reject with HTTP 400.
    if (
      !dataSource ||
      dataSource.schema === null ||
      dataSource.schema === undefined ||
      isGroupedAggregateWithoutSeries
    ) {
      commit('UPDATE_DATA', {
        dataSourceId,
        values: { _error: true },
      })
      return
    }

    const { $client } = this
    await loadDataSource({ commit, state }, dataSourceId, () =>
      DataSourceService($client).dispatch(
        dataSourceId,
        dispatchBody(getters.getFilterValues)
      )
    )
  },
  async deleteWidget({ dispatch }, widgetId) {
    const { $client } = this
    await WidgetService($client).delete(widgetId)
    dispatch('handleWidgetDeleted', widgetId)
  },
  async handleWidgetDeleted({ commit, dispatch, getters }, widgetId) {
    const widget = getters.getWidgetById(widgetId)
    if (!widget) {
      return
    }
    const wasFiltering = getters.getFilterValues[widgetId] !== undefined
    commit('DELETE_WIDGET', widgetId)
    if (wasFiltering) {
      await dispatch('dispatchWidgets', affectedWidgetIds(widget))
    }
  },
  /**
   * Jadawel fork: a widget somebody else added, or that an undo brought back.
   */
  async handleWidgetCreated({ commit, dispatch, getters }, widget) {
    if (!getters.getWidgetById(widget.id)) {
      commit('ADD_WIDGET', widget)
    }
    await dispatch('fetchNewDataSources', widget.dashboard_id)
    await dispatch('refreshFilterWidgets')
  },
  /**
   * Jadawel fork: applies a widget as the server has it now. When that changes what a
   * filter in use does, the widgets it changed before or changes now are read again.
   *
   * @param before The values the server had, if the widget already shows the new ones.
   */
  async applySavedWidget(
    { commit, dispatch, getters, state },
    { widgetId, values, before = {} }
  ) {
    const widget = getters.getWidgetById(widgetId)
    if (!widget) {
      return
    }
    if (!isFilterWidget(widget)) {
      commit('UPDATE_WIDGET', { widgetId, values })
      return
    }
    const old = { ...widget, ...before }
    const effect = (filter) => {
      const value = usableValue(filter, state.filterValues[widgetId])
      return value === null
        ? null
        : JSON.stringify([
            value,
            filter.operator,
            filter.targets,
            affectedWidgetIds(filter),
          ])
    }
    const effectBefore = effect(old)
    commit('UPDATE_WIDGET', { widgetId, values })
    const saved = getters.getWidgetById(widgetId)
    if (effectBefore !== effect(saved)) {
      await dispatch('dispatchWidgets', [
        ...affectedWidgetIds(old),
        ...affectedWidgetIds(saved),
      ])
    }
  },
  /**
   * Jadawel fork: a filter's links depend on the tables of the widgets it is linked to,
   * so the filters are read again after one of those changed.
   */
  async refreshFilterWidgets({ dispatch, getters, state }) {
    if (!state.widgets.some(isFilterWidget)) {
      return
    }
    const { $client } = this
    let widgets = []
    try {
      const { data } = await WidgetService($client).getAllWidgets(
        state.dashboardId
      )
      widgets = data.filter(isFilterWidget)
    } catch (error) {
      // The server still applies the links as they are; only this page's picture of
      // them is older until it is opened again.
      error.handler?.handled()
    }
    for (const widget of widgets) {
      if (getters.getWidgetById(widget.id)) {
        await dispatch('applySavedWidget', {
          widgetId: widget.id,
          values: { link_state: widget.link_state },
        })
      }
    }
  },
  async setFilterValue(
    { commit, dispatch, getters, state },
    { widgetId, value }
  ) {
    const widget = getters.getWidgetById(widgetId)
    const before = JSON.stringify(getters.getFilterValues[widgetId])
    const values = { ...state.filterValues }
    const usable = usableValue(widget, value)
    if (usable === null) {
      delete values[widgetId]
    } else {
      values[widgetId] = usable
    }
    commit('SET_FILTER_VALUES', values)
    if (JSON.stringify(getters.getFilterValues[widgetId]) !== before) {
      await dispatch('dispatchWidgets', affectedWidgetIds(widget))
    }
  },
  async clearFilters({ commit, dispatch, getters }) {
    const widgetIds = Object.keys(getters.getFilterValues).flatMap((id) =>
      affectedWidgetIds(getters.getWidgetById(Number(id)))
    )
    commit('SET_FILTER_VALUES', {})
    await dispatch('dispatchWidgets', widgetIds)
  },
  async dispatchWidgets({ dispatch, getters }, widgetIds) {
    const dataSourceIds = widgetIds
      .map((id) => getters.getWidgetById(id)?.data_source_id)
      .filter(Boolean)
    await Promise.all(
      [...new Set(dataSourceIds)].map((id) =>
        dispatch('dispatchDataSource', id)
      )
    )
  },
}

export const getters = {
  getDashboardId(state) {
    return state.dashboardId
  },
  isEditMode(state) {
    return state.editMode
  },
  isLoading(state) {
    return state.loading
  },
  isEmpty(state) {
    return state.widgets.length === 0
  },
  getWidgetById: (state, getters) => (widgetId) => {
    return state.widgets.find((widget) => widget.id === widgetId)
  },
  getWidgets(state) {
    return state.widgets.toSorted((a, b) => a.order - b.order)
  },
  getSelectedWidgetId(state) {
    return state.selectedWidgetId
  },
  getSelectedWidget(state) {
    return state.widgets.find((widget) => widget.id === state.selectedWidgetId)
  },
  getDataSourceById: (state, getters) => (dataSourceId) => {
    return state.dataSources.find(
      (dataSource) => dataSource.id === dataSourceId
    )
  },
  getData(state) {
    return state.data
  },
  getDataForDataSource: (state, getters) => (dataSourceId) => {
    return state.data[dataSourceId]
  },
  /** What each filter in use narrows by, by widget id. */
  getFilterValues(state) {
    const values = {}
    state.widgets.filter(isFilterWidget).forEach((widget) => {
      const value = usableValue(widget, state.filterValues[widget.id])
      if (value !== null) {
        values[widget.id] = value
      }
    })
    return values
  },
  getIntegrations(state) {
    return state.integrations
  },
  getIntegrationById: (state) => (integrationId) => {
    return state.integrations.find(
      (integration) => integration.id === integrationId
    )
  },
}

export default {
  namespaced: true,
  state,
  getters,
  actions,
  mutations,
}
