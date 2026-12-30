import { mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import { vi } from 'vitest'

import HtmlPageStarter from '@jadawel/modules/arabase/views/components/HtmlPageStarter'

const { notifyIf } = vi.hoisted(() => ({ notifyIf: vi.fn() }))
vi.mock('@jadawel/modules/core/utils/error', () => ({ notifyIf }))

describe('HtmlPageStarter', () => {
  const database = { id: 1, workspace: { id: 7 } }
  const view = { id: 4660, name: 'Shop' }
  const tables = [
    { id: 5, name: 'Customers' },
    { id: 6, name: 'Invoices' },
  ]
  let post, get, dispatch

  const mountStarter = () =>
    mountSuspended(HtmlPageStarter, {
      props: { database, view },
      global: {
        mocks: {
          $client: { post, get },
          $store: { dispatch },
          $t: (key) => key,
          $i18n: { locale: 'ar' },
        },
      },
    })

  beforeEach(() => {
    notifyIf.mockReset()
    post = vi.fn().mockResolvedValue({ data: tables })
    get = vi.fn().mockResolvedValue({ data: { id: 4660, html: '<p>app</p>' } })
    dispatch = vi.fn().mockResolvedValue()
  })

  test('makes the app in the language of the screen and shows it', async () => {
    const wrapper = await mountStarter()
    await wrapper.get('button').trigger('click')
    await flushPromises()

    expect(post.mock.calls).toEqual([
      ['/arabase/pages/4660/starter/', { language: 'ar' }],
    ])
    expect(dispatch.mock.calls).toEqual([
      ['table/forceUpsert', { database, data: tables[0] }],
      ['table/forceUpsert', { database, data: tables[1] }],
      ['view/forceUpdate', { view, values: { id: 4660, html: '<p>app</p>' } }],
    ])
    expect(notifyIf).not.toHaveBeenCalled()
  })

  test('a second press while it works does nothing', async () => {
    let finish
    post.mockReturnValue(new Promise((resolve) => (finish = resolve)))
    const wrapper = await mountStarter()
    wrapper.vm.create()
    wrapper.vm.create()
    expect(post).toHaveBeenCalledTimes(1)
    finish({ data: tables })
    await flushPromises()
  })

  test('a refusal is told and the button works again', async () => {
    const error = new Error('no')
    post.mockRejectedValue(error)
    const wrapper = await mountStarter()
    await wrapper.get('button').trigger('click')
    await flushPromises()

    expect(notifyIf).toHaveBeenCalledWith(error, 'view')
    expect(dispatch).not.toHaveBeenCalled()
    expect(wrapper.vm.creating).toBe(false)
  })
})
