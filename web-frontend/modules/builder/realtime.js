import { generateHash } from '@jadawel/modules/core/utils/hashing'
import { ELEMENT_EVENTS } from '@jadawel/modules/builder/enums'

/**
 * Returns the matching page and builder for a given page ID.
 * Checks both the selected page and the shared page.
 */
const getPageContext = (store, pageId) => {
  const selectedPage = store.getters['page/getSelected']
  const builder = store.getters['application/get'](selectedPage?.builder_id)
  if (!builder) return null // Sometimes we don't have the builder somehow

  const sharedPage = store.getters['page/getSharedPage'](builder)
  const pages = [selectedPage, sharedPage]
  const page = pages.find((p) => p?.id === pageId)
  if (!page) return null

  return { page, builder, pages }
}

/**
 * Lets the elements that show a data source know that it changed.
 */
const emitDataSourceEvent = (
  store,
  { builder, pages },
  event,
  dataSourceId
) => {
  store.dispatch('element/emitElementEvent', {
    event,
    elements: pages.filter(Boolean).flatMap((page) => page.elements),
    dataSourceId,
    builder,
  })
}

export const registerRealtimeEvents = (realtime) => {
  // Page events
  realtime.registerEvent('page_created', ({ store }, data) => {
    const builder = store.getters['application/get'](data.page.builder_id)
    if (builder === undefined) return

    store.dispatch('page/forceCreate', { builder, page: data.page })
  })

  realtime.registerEvent('page_updated', ({ store }, data) => {
    const builder = store.getters['application/get'](data.page.builder_id)
    if (builder !== undefined) {
      const page = store.getters['page/getAllPages'](builder).find(
        (p) => p.id === data.page.id
      )
      if (page !== undefined) {
        store.dispatch('page/forceUpdate', {
          builder,
          page,
          values: data.page,
        })
      }
    }
  })

  realtime.registerEvent('page_deleted', ({ store }, data) => {
    const builder = store.getters['application/get'](data.builder_id)
    if (builder !== undefined) {
      const page = store.getters['page/getAllPages'](builder).find(
        (p) => p.id === data.page_id
      )
      if (page !== undefined) {
        store.dispatch('page/forceDelete', {
          builder,
          page,
        })
      }
    }
  })

  realtime.registerEvent('pages_reordered', ({ store, app }, data) => {
    const builder = store.getters['application/getAll'].find(
      (application) => generateHash(application.id) === data.builder_id
    )
    if (builder !== undefined) {
      store.commit('page/ORDER_PAGES', {
        builder,
        order: data.order,
        isHashed: true,
      })
    }
  })

  // Element events
  realtime.registerEvent('element_created', ({ store }, data) => {
    const ctx = getPageContext(store, data.element.page_id)
    if (!ctx) return

    store.dispatch('element/forceCreate', {
      page: ctx.page,
      element: data.element,
      beforeId: data.before_id,
    })
  })

  realtime.registerEvent('elements_created', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    data.elements.forEach((element) => {
      store.dispatch('element/forceCreate', { page: ctx.page, element })
    })
    ;(data.workflow_actions ?? []).forEach((workflowAction) => {
      store.dispatch('builderWorkflowAction/forceCreate', {
        page: ctx.page,
        workflowAction,
      })
    })
  })

  realtime.registerEvent('element_deleted', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    // The elements inside the deleted one come first.
    const elementIds = data.element_ids ?? [data.element_id]
    elementIds.forEach((elementId) => {
      store.dispatch('element/forceDelete', {
        builder: ctx.builder,
        page: ctx.page,
        elementId,
      })
    })
  })

  realtime.registerEvent('element_updated', ({ store }, { element }) => {
    const ctx = getPageContext(store, element.page_id)
    if (!ctx) return

    store.dispatch('element/forceUpdate', {
      builder: ctx.builder,
      page: ctx.page,
      element,
      values: element,
      viaRealtime: true,
    })
  })

  realtime.registerEvent('element_moved', ({ store }, data) => {
    const target = getPageContext(store, data.page_id)
    const source = getPageContext(store, data.source_page_id)
    if (!target && !source) return

    store.dispatch('element/applyMove', {
      builder: (target ?? source).builder,
      sourcePage: source?.page ?? null,
      targetPage: target?.page ?? null,
      elements: data.elements,
    })
  })

  realtime.registerEvent(
    'element_orders_recalculated',
    ({ store, app }, data) => {
      const selectedPage = store.getters['page/getSelected']
      const builder = store.getters['application/getById'](
        selectedPage.builder_id
      )
      if (generateHash(selectedPage.id) === data.page_id) {
        store.dispatch('element/fetch', {
          builder,
          page: selectedPage,
        })
      }
    }
  )

  realtime.registerEvent('elements_moved', ({ store }, { elements }) => {
    elements.forEach((element) => {
      const ctx = getPageContext(store, element.page_id)
      if (!ctx) return

      store.dispatch('element/forceUpdate', {
        builder: ctx.builder,
        page: ctx.page,
        element,
        values: {
          order: element.order,
          place_in_container: element.place_in_container,
        },
      })
    })
  })

  // Data source events
  realtime.registerEvent('data_source_created', ({ store }, data) => {
    const ctx = getPageContext(store, data.data_source.page_id)
    if (!ctx) return

    store.dispatch('dataSource/forceCreate', {
      page: ctx.page,
      dataSource: data.data_source,
      beforeId: data.before_id,
    })
    // A restored data source can still be used by elements.
    emitDataSourceEvent(
      store,
      ctx,
      ELEMENT_EVENTS.DATA_SOURCE_AFTER_UPDATE,
      data.data_source.id
    )
  })

  realtime.registerEvent('data_source_updated', ({ store }, data) => {
    const selectedPage = store.getters['page/getSelected']
    const ctx =
      getPageContext(store, data.data_source.page_id) ??
      getPageContext(store, selectedPage?.id)
    if (!ctx) return

    store.dispatch('dataSource/applyUpdate', {
      pages: ctx.pages.filter(Boolean),
      dataSource: data.data_source,
    })
    emitDataSourceEvent(
      store,
      ctx,
      ELEMENT_EVENTS.DATA_SOURCE_AFTER_UPDATE,
      data.data_source.id
    )
  })

  realtime.registerEvent('data_source_deleted', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    store.dispatch('dataSource/forceDelete', {
      page: ctx.page,
      dataSourceId: data.data_source_id,
    })
    store.dispatch('dataSourceContent/clearDataSourceContent', {
      page: ctx.page,
      dataSourceId: data.data_source_id,
    })
    emitDataSourceEvent(
      store,
      ctx,
      ELEMENT_EVENTS.DATA_SOURCE_REMOVED,
      data.data_source_id
    )
  })

  // Workflow action events
  realtime.registerEvent('workflow_action_created', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    store.dispatch('builderWorkflowAction/forceCreate', {
      page: ctx.page,
      workflowAction: data.workflow_action,
    })
  })

  realtime.registerEvent('workflow_action_updated', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    store.dispatch('builderWorkflowAction/forceUpdate', {
      page: ctx.page,
      workflowAction: data.workflow_action,
      values: data.workflow_action,
      viaRealtime: true,
    })
  })

  realtime.registerEvent('workflow_action_deleted', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    store.dispatch('builderWorkflowAction/forceDelete', {
      page: ctx.page,
      workflowActionId: data.workflow_action_id,
    })
  })

  realtime.registerEvent('workflow_actions_reordered', ({ store }, data) => {
    const ctx = getPageContext(store, data.page_id)
    if (!ctx) return

    store.dispatch('builderWorkflowAction/forceOrder', {
      page: ctx.page,
      order: data.order,
    })
  })

  // Theme events
  realtime.registerEvent('theme_updated', ({ store }, data) => {
    const builder = store.getters['application/get'](data.builder_id)
    if (!builder) return

    store.dispatch('theme/forceUpdate', {
      builder,
      values: data.properties,
    })
  })
}
