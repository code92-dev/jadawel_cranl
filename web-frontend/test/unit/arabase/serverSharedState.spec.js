/**
 * The server renders the pages of every visitor in one process, and a module is only
 * evaluated once. A store whose state is a plain object is therefore shared: what one
 * visitor loaded ended up in the page of the next one. The state must be a function, so
 * that every store gets its own.
 */
import { createStore } from 'vuex'

const storeModules = {
  ...import.meta.glob('/modules/*/store/**/*.js', { eager: true }),
  ...import.meta.glob('/modules/*/**/store.js', { eager: true }),
}

const states = Object.entries(storeModules)
  .map(([path, module]) => [path, module.default?.state ?? module.state])
  .filter(([, state]) => state !== undefined)

describe('store state on the server', () => {
  test('the store modules are found', () => {
    expect(states.length).toBeGreaterThan(40)
  })

  test.each(states)('%s has its own state per store', (path, state) => {
    expect(typeof state).toBe('function')
    expect(state()).not.toBe(state())
  })

  test('no store asks Nuxt for the current app', () => {
    // After an `await` that is whichever visitor the server is busy with, so the
    // request went out with their session. `this` is always the store's own app.
    const sources = import.meta.glob('/modules/*/store/**/*.js', {
      eager: true,
      query: '?raw',
      import: 'default',
    })
    const offenders = Object.entries(sources)
      .filter(([, source]) => source.includes('useNuxtApp()'))
      .map(([path]) => path)
    expect(Object.keys(sources).length).toBeGreaterThan(40)
    expect(offenders).toEqual([])
  })

  test('a request for an element does not abort the one of another visitor', async () => {
    const elementContent = (
      await import('@jadawel/modules/builder/store/elementContent')
    ).default
    const signals = []
    const visit = () => {
      const store = createStore({ modules: { elementContent } })
      store.$registry = {
        get: () => ({ getDefaultCollectionFields: () => [] }),
      }
      store.$i18n = { t: (key) => key }
      store.$client = {
        post: (url, data, config) => {
          signals.push(config.signal)
          return new Promise(() => {})
        },
      }
      store.dispatch('elementContent/fetchElementContent', {
        page: { id: 1, shared: false },
        element: {
          id: 1,
          data_source_id: 1,
          _: { content: [], hasNextPage: true },
        },
        dataSource: { id: 1, type: 'local_jadawel_list_rows', schema: {} },
        range: [0, 20],
        data: {},
        mode: 'public',
      })
    }
    visit()
    visit()
    expect(signals).toHaveLength(2)
    expect(signals.map((signal) => signal.aborted)).toEqual([false, false])
  })

  test('the rows of a grouped grid are never those of another visitor', async () => {
    const { actions } =
      await import('@jadawel/modules/database/store/view/grid')
    const visit = (secret) => {
      const get = vi.fn(async () => ({
        data: { results: [], count: 1, secret },
      }))
      const store = {
        $client: { get },
        $config: { public: {} },
        $registry: {},
      }
      const context = {
        commit: () => {},
        rootGetters: { 'page/view/public/getIsPublic': false },
        state: { groupBy: {}, activeGroupBys: [] },
        getters: {
          getActiveGroupBys: [],
          getBufferRequestSize: 40,
          getCount: 1,
          getServerSearchTerm: '',
          getAdhocGrouping: false,
          getAdhocSorting: false,
          getAdhocFiltering: false,
          isGroupByMode: true,
        },
      }
      const rows = actions.fetchGroupByRowsForSections.call(store, context, {
        gridId: 1,
        view: { filters: [], sortings: [], group_bys: [] },
        fields: [],
        sections: [{ absoluteRowOffset: 0, startPosition: 0, endPosition: 1 }],
        layout: { items: [] },
      })
      return { get, rows }
    }

    const [admin, guest] = [visit('admin'), visit('guest')]

    expect((await admin.rows).secret).toBe('admin')
    expect((await guest.rows).secret).toBe('guest')
  })
})
