import { mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { createStore } from 'vuex'

import HtmlPageView from '@jadawel/modules/arabase/views/components/HtmlPageView'
import HtmlPageViewHeader from '@jadawel/modules/arabase/views/components/HtmlPageViewHeader'
import * as pageStore from '@jadawel/modules/arabase/views/store/htmlPageView'
import viewStore from '@jadawel/modules/database/store/view'

/**
 * A window that stays open while its page changes, with the real stores and a small
 * server that knows which document is approved, as the real one does.
 */
describe('an interactive page that changes while it is open', () => {
  const tables = {
    customers: { name: 'Customers', fields: [], can: { read: true } },
  }

  class Server {
    constructor() {
      this.view = {
        id: 3,
        name: 'Shop',
        type: 'html_page',
        order: 1,
        html: '<h1>v1</h1>',
        allow_external_resources: false,
        row_limit: 200,
      }
      this.approved = this.digest()
      this.revision = 1
      this.carries = false
      this.calls = []
      this.release = null
    }

    digest() {
      return `digest of ${this.view.html} ${this.view.allow_external_resources}`
    }

    change(values) {
      const keep = this.carries && this.approved === this.digest()
      Object.assign(this.view, values)
      if (keep) {
        this.approved = this.digest()
      }
    }

    getView() {
      return {
        ...this.view,
        content_security_policy: `policy ${this.view.allow_external_resources}`,
        page_app: {
          enabled: true,
          kit: false,
          revision: this.revision,
          content_digest: this.digest(),
        },
      }
    }

    getApp() {
      const isApproved = this.approved === this.digest()
      return {
        enabled: true,
        revision: this.revision,
        content_digest: this.digest(),
        runtime: {
          can_save: isApproved,
          reason: isApproved ? null : 'changed',
          user: { name: 'Noura' },
          screens: [],
          tables: isApproved ? tables : {},
        },
        approval: {
          status: isApproved ? 'approved' : 'document_changed',
          request_digest: `request for ${this.digest()}`,
          requested_via: 'mcp',
          requested_by: 'Noura',
          requested_at: '2026-12-30T10:00:00Z',
          approved_by: 'Noura',
          approved_at: '2026-12-30T10:00:00Z',
          is_new: false,
          external_resources: this.view.allow_external_resources,
          can_approve: true,
          can_withdraw: true,
          tables: [],
        },
      }
    }

    client() {
      return {
        get: async (url) => {
          if (url === '/arabase/pages/3/app/') {
            return { data: this.getApp() }
          }
          if (url === '/database/views/3/') {
            return { data: this.getView() }
          }
          return { data: { artifact_state: 'unmanaged', results: [] } }
        },
        patch: async (url, values) => {
          if (this.release) {
            await this.release
          }
          this.change(values)
          return { data: this.getView() }
        },
        post: async (url, body, config) => {
          if (url.endsWith('/approve/')) {
            if (body.request_digest !== this.getApp().approval.request_digest) {
              throw Object.assign(new Error(), {
                response: { data: { detail: 'changed' } },
              })
            }
            this.approved = this.digest()
            this.revision += 1
            return { data: this.getApp() }
          }
          const { document } = config.params
          this.calls.push(document)
          return { data: { results: [], count: 0 } }
        },
      }
    }
  }

  let wrappers = []
  afterEach(() => {
    wrappers.forEach((wrapper) => wrapper.unmount())
    wrappers = []
  })

  const openWindow = async (server) => {
    const store = createStore({
      state: { table: { loading: false } },
      modules: {
        view: { namespaced: true, ...viewStore },
        undoRedo: {
          namespaced: true,
          actions: { updateCurrentScopeSet() {} },
        },
        page: {
          namespaced: true,
          modules: {
            view: {
              namespaced: true,
              modules: { html_page: { namespaced: true, ...pageStore } },
            },
          },
        },
      },
    })
    store.$client = server.client()
    store.$registry = {
      get: () => ({ populate: (item) => item, isShared: () => false }),
    }
    store.commit('view/SET_ITEMS', [{ ...server.getView(), _: {} }])
    const view = store.getters['view/get'](3)

    const options = {
      props: {
        database: { id: 1, workspace: { id: 1 } },
        table: { id: 1 },
        view,
        fields: [],
        readOnly: false,
        storePrefix: 'page/',
      },
      global: {
        mocks: {
          $store: store,
          $client: store.$client,
          $i18n: { locale: 'ar' },
          $hasPermission: () => true,
        },
        stubs: {
          McpArtifactApprovalPanel: true,
          HtmlPageOnboarding: true,
          HtmlPageSourceModal: true,
          HtmlPageSettingsContext: true,
          Modal: {
            methods: { show() {}, hide() {} },
            template: '<div><slot /></div>',
          },
        },
      },
    }
    const page = await mountSuspended(HtmlPageView, options)
    const header = await mountSuspended(HtmlPageViewHeader, options)
    wrappers.push(page, header)
    await flushPromises()

    // What the document in the frame is told and gets, from its first word on.
    const connect = () => {
      const frame = page.vm.$refs.frame
      if (!frame.contentWindow) {
        Object.defineProperty(frame, 'contentWindow', { value: {} })
      }
      const sent = []
      const port = {
        postMessage: (message) => sent.push(message),
        close: () => {},
      }
      page.vm.onMessage({
        source: frame.contentWindow,
        data: { type: 'jadawel:ready' },
        ports: [port],
      })
      return {
        html: frame.getAttribute('srcdoc'),
        states: () =>
          sent
            .filter(({ type }) => type === 'jadawel:state')
            .map(({ payload }) => payload),
        async read() {
          port.onmessage({
            data: {
              type: 'jadawel:call',
              id: 1,
              method: 'list',
              table: 'customers',
              params: {},
            },
          })
          await flushPromises()
        },
      }
    }
    const save = (values) => header.vm.update(values)
    const status = () =>
      page.findComponent({ name: 'PageAppApprovalPanel' }).vm.approval?.status
    const button = (name) => page.find(`[data-test-id="${name}-page-app"]`)
    return { store, page, view, connect, save, status, button }
  }

  const changes = [
    ['the HTML', { html: '<h1>v2</h1>' }, '<h1>v2</h1>'],
    ['external resources', { allow_external_resources: true }, 'policy true'],
  ]

  test.each(changes)(
    'own change of %s: this window goes on with the approved page',
    async (_name, values, shown) => {
      const server = new Server()
      server.carries = true
      const { connect, save, status } = await openWindow(server)
      expect(connect().states().pop().app.reason).toBe(null)

      await save(values)
      await flushPromises()

      const page = connect()
      expect(page.html).toContain(shown)
      expect(page.states().map(({ app }) => app.reason)).toEqual([null])
      expect(page.states()[0].tables).toEqual(tables)
      expect(status()).toBe('approved')
      await page.read()
      expect(server.calls).toEqual([server.digest()])
    }
  )

  test.each(changes)(
    'own change of %s that ends the approval: this window says so',
    async (_name, values, shown) => {
      const server = new Server()
      const { connect, save, status } = await openWindow(server)
      expect(status()).toBe('approved')

      await save(values)
      // Not the old answer about the new document, not even until the next one.
      expect(status()).not.toBe('approved')
      await flushPromises()

      const page = connect()
      expect(page.html).toContain(shown)
      expect(page.states().map(({ app }) => app.reason)).toEqual(['changed'])
      expect(page.states()[0].tables).toEqual({})
      expect(status()).toBe('document_changed')
    }
  )

  test.each(changes)(
    'while a change of %s is being saved no new document uses the old approval',
    async (_name, values, shown) => {
      const server = new Server()
      const old = server.digest()
      let release
      server.release = new Promise((resolve) => (release = resolve))
      const { connect, save } = await openWindow(server)

      const saving = save(values)
      await flushPromises()
      const during = connect()
      if (during.html.includes(shown)) {
        expect(during.states().pop()?.tables ?? {}).toEqual({})
        await during.read()
        expect(server.calls).not.toContain(old)
      }

      release()
      await saving
      const after = connect()
      expect(after.html).toContain(shown)
      await flushPromises()
      expect(after.states().map(({ app }) => app.reason)).toEqual(['changed'])
      server.calls = []
      await after.read()
      expect(server.calls).toEqual([server.digest()])
      expect(server.digest()).not.toBe(old)
    }
  )

  test('a change elsewhere that never arrived is found when approving', async () => {
    const server = new Server()
    server.approved = null
    const { page, view, connect, button } = await openWindow(server)
    page.findComponent({ name: 'PageAppApprovalPanel' }).vm.show()
    await flushPromises()

    // An assistant changes the page; no live update reaches this window.
    server.change({ html: '<h1>v2</h1>' })
    await button('approve').trigger('click')
    await flushPromises()

    expect(server.approved).toBe(null)
    expect(page.text()).toContain('pageAppApproval.problems.changed')
    expect(view.html).toBe('<h1>v2</h1>')
    expect(connect().html).toContain('<h1>v2</h1>')
    expect(button('approve').attributes('disabled')).toBeDefined()

    await button('recheck').trigger('click')
    await flushPromises()
    expect(button('approve').attributes('disabled')).toBeUndefined()
    await button('approve').trigger('click')
    await flushPromises()
    expect(server.approved).toBe(server.digest())
  })

  test('opening the approval brings an older window up to date first', async () => {
    const server = new Server()
    server.approved = null
    const { page, store, view, button } = await openWindow(server)
    server.change({ html: '<h1>v2</h1>' })
    await store.dispatch('page/view/html_page/fetchApp', { viewId: 3 })
    expect(button('approve').attributes('disabled')).toBeDefined()

    page.findComponent({ name: 'PageAppApprovalPanel' }).vm.show()
    await flushPromises()
    expect(view.html).toBe('<h1>v2</h1>')
    // It changed under the eyes of the person, so they confirm that they looked.
    const recheck = button('recheck')
    if (recheck.exists()) {
      await recheck.trigger('click')
    }
    expect(button('approve').attributes('disabled')).toBeUndefined()
  })
})
