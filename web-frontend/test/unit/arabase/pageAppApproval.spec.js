import { readFileSync } from 'node:fs'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { reactive } from 'vue'

import PageAppApprovalPanel from '@jadawel/modules/arabase/views/components/PageAppApprovalPanel'
import { pageRouteQuery } from '@jadawel/modules/arabase/views/utils/pageRoute'

/**
 * The one place where a person says yes. What matters: it says in words what the
 * page may do and what is new, and it approves exactly what it showed.
 */
describe('PageAppApprovalPanel', () => {
  const right = (name, isNew = false) => ({ right: name, is_new: isNew })
  const customers = {
    key: 'customers',
    name: 'Customers',
    is_new: false,
    rights: [right('read'), right('add', true)],
    every_field: false,
    fields: [
      { id: 1, name: 'Name', is_new: false },
      { id: 2, name: 'Age', is_new: true },
    ],
    hidden_fields: 0,
    protected_fields: 1,
    missing: false,
  }
  const approval = {
    status: 'asks_for_more',
    requested_version: 4,
    request_digest: 'request-4',
    requested_by: 'Noura',
    requested_at: '2026-12-30T10:00:00Z',
    requested_via: 'mcp',
    approved_by: 'Sara',
    approved_at: '2026-12-29T10:00:00Z',
    is_new: false,
    tables: [customers],
    can_approve: true,
    can_withdraw: true,
  }

  const mountPanel = async (
    changes = {},
    { post, digest = 'digest-1' } = {}
  ) => {
    const dispatch = vi.fn(() => Promise.resolve())
    // Reactive, as in the store: a live update replaces what is in it.
    const app = reactive({
      content_digest: 'digest-1',
      approval: { ...approval, ...changes },
    })
    const wrapper = await mountSuspended(PageAppApprovalPanel, {
      props: {
        view: { id: 3, page_app: { content_digest: digest } },
        storePrefix: 'page/',
        bar: true,
      },
      global: {
        mocks: {
          $store: {
            getters: {
              'page/view/html_page/getAppViewId': 3,
              'page/view/html_page/getApp': app,
            },
            dispatch,
          },
          $client: { post },
        },
        stubs: {
          Modal: {
            methods: { show() {}, hide() {} },
            template: '<div><slot /></div>',
          },
        },
      },
    })
    wrapper.vm.show()
    await flushPromises()
    return { wrapper, dispatch, app }
  }
  const button = (wrapper, name) =>
    wrapper.find(`[data-test-id="${name}-page-app"]`)

  test('it says what the page may do and what is new', async () => {
    const { wrapper } = await mountPanel()
    const text = wrapper.text()
    expect(text).toContain('pageAppApproval.sentence')
    expect(text).toContain('pageAppApproval.newRights')
    expect(text).toContain('pageAppApproval.newFields')
    expect(text).toContain('pageAppApproval.protectedFields')
    expect(text).toContain('pageAppApproval.trust')
    expect(wrapper.vm.newRights(customers)).toBe('pageAppApproval.rights.add')
    expect(wrapper.vm.newFields(customers)).toBe('Age')
  })

  test.each(['mcp', 'sanad', 'copy', 'starter'])(
    'a request made through %s is explained in both languages',
    async (via) => {
      for (const language of ['en', 'ar']) {
        // Read as a file: an imported one arrives compiled.
        const texts = JSON.parse(
          readFileSync(`modules/arabase/locales/${language}.json`, 'utf8')
        )
        expect(texts.pageAppApproval.requested[via]).toContain('{date}')
      }
      const { wrapper } = await mountPanel({ requested_via: via })
      expect(wrapper.text()).toContain(`pageAppApproval.requested.${via}`)
    }
  )

  test('it says when external resources are switched on', async () => {
    const off = await mountPanel({ external_resources: false })
    expect(off.wrapper.text()).not.toContain('pageAppApproval.external')
    const on = await mountPanel({ external_resources: true })
    expect(on.wrapper.text()).toContain('pageAppApproval.external')
  })

  test('a first request marks nothing as new', async () => {
    const { wrapper } = await mountPanel({ is_new: true, status: 'waiting' })
    expect(wrapper.text()).not.toContain('pageAppApproval.newRights')
    expect(wrapper.text()).not.toContain('pageAppApproval.newFields')
  })

  test('approving names exactly what was shown', async () => {
    const post = vi.fn(() => Promise.resolve({ data: { revision: 5 } }))
    const { wrapper, dispatch } = await mountPanel({}, { post })
    await button(wrapper, 'approve').trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith('/arabase/pages/3/app/approve/', {
      request_digest: 'request-4',
    })
    expect(dispatch).toHaveBeenCalledWith('page/view/html_page/setApp', {
      viewId: 3,
      app: { revision: 5 },
    })
  })

  test('a request that changed meanwhile is loaded again, not approved', async () => {
    const post = vi.fn(() =>
      Promise.reject(
        Object.assign(new Error(), {
          response: { data: { detail: 'changed' } },
        })
      )
    )
    const { wrapper, dispatch } = await mountPanel({}, { post })
    await button(wrapper, 'approve').trigger('click')
    await flushPromises()
    expect(dispatch.mock.calls.map(([name]) => name)).toEqual([
      'view/refreshViewAndDefaultValues',
      'page/view/html_page/fetchApp',
    ])
    expect(wrapper.text()).toContain('pageAppApproval.problems.changed')
  })

  test('what arrives while the screen is open has to be looked at first', async () => {
    const post = vi.fn(() => Promise.resolve({ data: {} }))
    const { wrapper, app } = await mountPanel({}, { post })
    app.approval = { ...app.approval, request_digest: 'request-5' }
    await flushPromises()
    expect(wrapper.text()).toContain('pageAppApproval.problems.changed')
    expect(button(wrapper, 'approve').attributes('disabled')).toBeDefined()
    await button(wrapper, 'approve').trigger('click')
    await wrapper.vm.run('approve')
    expect(post).not.toHaveBeenCalled()

    await button(wrapper, 'recheck').trigger('click')
    expect(wrapper.text()).not.toContain('pageAppApproval.problems.changed')
    await button(wrapper, 'approve').trigger('click')
    expect(post.mock.calls).toEqual([
      ['/arabase/pages/3/app/approve/', { request_digest: 'request-5' }],
    ])
  })

  test('signed in as somebody else it says why it was refused', async () => {
    const post = vi.fn(() =>
      Promise.reject(
        Object.assign(new Error(), {
          response: { data: { detail: 'impersonated' } },
        })
      )
    )
    const { wrapper } = await mountPanel({}, { post })
    await button(wrapper, 'approve').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('pageAppApproval.problems.impersonated')
  })

  test('a window on an older document cannot approve', async () => {
    const { wrapper } = await mountPanel({}, { digest: 'digest-0' })
    expect(button(wrapper, 'approve').attributes('disabled')).toBeDefined()
  })

  test('who lacks a right is told so and gets no button', async () => {
    const { wrapper } = await mountPanel({
      can_approve: false,
      tables: [{ ...customers, name: null, missing: true }],
    })
    expect(button(wrapper, 'approve').exists()).toBe(false)
    expect(wrapper.text()).toContain('pageAppApproval.missingRights')
  })

  test('an approved page can be withdrawn and shows no bar', async () => {
    const post = vi.fn(() => Promise.resolve({ data: {} }))
    const { wrapper } = await mountPanel(
      {
        status: 'approved',
        tables: [{ ...customers, rights: [right('read')], fields: [] }],
      },
      { post }
    )
    expect(wrapper.find('.page-app-approval').exists()).toBe(false)
    expect(button(wrapper, 'approve').exists()).toBe(false)
    await button(wrapper, 'withdraw').trigger('click')
    expect(post.mock.calls[0][0]).toBe('/arabase/pages/3/app/withdraw/')
  })
})

test("the full-screen link carries only the page's part of the address", () => {
  expect(
    pageRouteQuery({ screen: 'invoices', p_customer: '5', token: 'x' })
  ).toEqual({ screen: 'invoices', p_customer: '5' })
})
