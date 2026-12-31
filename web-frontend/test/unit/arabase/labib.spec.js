import flushPromises from 'flush-promises'
import { vi } from 'vitest'

import { isOwnPath, takeArrival } from '@jadawel/modules/arabase/labib/arrival'
import LabibLogin from '@jadawel/modules/arabase/labib/components/LabibLogin.vue'
import Labib from '@jadawel/modules/arabase/pages/labib.vue'
import { TestApp } from '@jadawel/test/helpers/testApp'

const URL_ = '/arabase/labib/'
const ORIGIN = 'https://app.jadawl.site'
const query = 'response_type=code&client_id=abc&state=s'
const request = Buffer.from(query).toString('base64url')
const encode = (value) =>
  Buffer.from(JSON.stringify(value)).toString('base64url')
const jwt = `${encode({ alg: 'none' })}.${encode({ user_id: 7 })}.x`
const session = {
  access_token: jwt,
  refresh_token: jwt,
  user_session: 'signed',
  user: {
    id: 7,
    username: 'noura@example.com',
    first_name: 'N',
    language: 'ar',
  },
}
const done = { ask: null, email: '', session: null, redirect_url: null }

describe('the page Labib sends people to', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
    testApp.mock.onGet('/settings/').reply(200, {})
    window.sessionStorage.clear()
  })

  afterEach(async () => {
    vi.unstubAllGlobals()
    await testApp.afterEach()
  })

  async function open(hash, ...answers) {
    const assign = vi.fn()
    vi.stubGlobal('location', {
      href: `${ORIGIN}/labib${hash}`,
      origin: ORIGIN,
      hash,
      assign,
    })
    answers.forEach(([status, data]) =>
      testApp.mock.onPost(URL_).replyOnce(status, data)
    )
    const wrapper = await testApp.mount(Labib, { route: '/labib' })
    await flushPromises()
    return { wrapper, assign }
  }

  const sent = () =>
    testApp.mock.history.post
      .filter(({ url }) => url === URL_)
      .map(({ data }) => JSON.parse(data))
  const get = (wrapper, name) => wrapper.find(`[data-test="${name}"]`)
  const signedIn = () => testApp.store.getters['auth/getUsername']
  const beOther = () =>
    testApp.authenticate({
      id: 1,
      username: 'me@example.com',
      preferences: {},
    })

  test('connects and goes back to Labib without a question', async () => {
    const back = 'http://127.0.0.1:5000/callback?code=c'
    const { assign } = await open(`#pass=v1.a.b&request=${request}`, [
      200,
      { ...done, session, redirect_url: back },
    ])
    expect(sent()).toEqual([{ labib_pass: 'v1.a.b', query, switch: false }])
    expect(assign).toHaveBeenCalledExactlyOnceWith(back)
    expect(signedIn()).toBe('noura@example.com')
    expect(window.sessionStorage).toHaveLength(0)
  })

  test('only signs in and opens the page the person wanted', async () => {
    const { assign } = await open('#pass=v1.a.b&next=%2Fpage%2F4', [
      200,
      { ...done, session },
    ])
    expect(sent()[0].query).toBeNull()
    expect(assign).toHaveBeenCalledExactlyOnceWith('/page/4')
  })

  test('asks before it leaves another account', async () => {
    beOther()
    const { wrapper, assign } = await open(
      `#pass=v1.a.b&request=${request}`,
      [200, { ...done, ask: 'switch', email: 'noura@example.com' }],
      [200, { ...done, session, redirect_url: 'http://127.0.0.1:5000/c' }]
    )
    expect(get(wrapper, 'labib-switch').exists()).toBe(true)
    expect(assign).not.toHaveBeenCalled()
    await get(wrapper, 'labib-use').trigger('click')
    await flushPromises()
    expect(sent()[1].switch).toBe(true)
    expect(signedIn()).toBe('noura@example.com')
    expect(assign).toHaveBeenCalledOnce()
  })

  test('staying in that account goes to the page that asks', async () => {
    beOther()
    const { wrapper, assign } = await open(`#pass=v1.a.b&request=${request}`, [
      200,
      { ...done, ask: 'switch', email: 'noura@example.com' },
    ])
    await get(wrapper, 'labib-stay').trigger('click')
    expect(assign).toHaveBeenCalledExactlyOnceWith(`/mcp-authorize/${request}`)
    expect(signedIn()).toBe('me@example.com')
  })

  test('goes on after a sign-in the account needs', async () => {
    const { wrapper } = await open(`#pass=v1.a.b&request=${request}`, [
      200,
      { ...done, ask: 'sign_in', email: 'noura@example.com' },
    ])
    expect(get(wrapper, 'labib-sign-in').exists()).toBe(true)
    // The login page comes back here without the part behind the `#`.
    const { assign } = await open('', [
      200,
      { ...done, redirect_url: 'http://127.0.0.1:5000/c' },
    ])
    expect(sent()[1]).toEqual({ labib_pass: 'v1.a.b', query, switch: false })
    expect(assign).toHaveBeenCalledOnce()
  })

  test('hands over to the consent page when a person has to decide', async () => {
    const { assign } = await open(`#pass=v1.a.b&request=${request}`, [
      409,
      { error: 'ERROR_LABIB_NEEDS_CONSENT' },
    ])
    expect(assign).toHaveBeenCalledExactlyOnceWith(`/mcp-authorize/${request}`)
  })

  test.each([
    ['', []],
    [
      `#pass=v1.a.b&request=${request}`,
      [400, { error: 'ERROR_LABIB_PASS_INVALID' }],
    ],
    ['#pass=v1.a.b&request=***', []],
    [
      `#pass=v1.a.b&request=${request}`,
      [200, { ...done, redirect_url: 'javascript:alert(1)' }],
    ],
  ])('explains what went wrong (%#)', async (hash, answer) => {
    const { wrapper, assign } = await open(
      hash,
      ...(answer.length ? [answer] : [])
    )
    expect(get(wrapper, 'labib-error').exists()).toBe(true)
    expect(get(wrapper, 'labib-retry').exists()).toBe(false)
    expect(assign).not.toHaveBeenCalled()
  })

  test('can be tried again when Jadawel did not answer', async () => {
    const { wrapper, assign } = await open(
      '#pass=v1.a.b',
      [503, {}],
      [200, { ...done, session }]
    )
    await get(wrapper, 'labib-retry').trigger('click')
    await flushPromises()
    expect(assign).toHaveBeenCalledExactlyOnceWith('/')
  })

  test.each([
    ['/page/4?a=1', true],
    ['javascript:alert(1)', false],
    ['//evil.example', false],
    ['/\\evil.example', false],
    ['/\t/evil.example', false],
    ['https://evil.example', false],
  ])('%j as the next page: %s', (next, ok) => {
    expect(isOwnPath(next, ORIGIN)).toBe(ok)
    const hash = `#${new URLSearchParams({ pass: 'p', next })}`
    const arrival = takeArrival({ hash, origin: ORIGIN }, window.sessionStorage)
    expect(arrival.next).toBe(ok ? next : '/')
  })
})

describe('the Labib button of the login page', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
    testApp.mock.onGet('/settings/').reply(200, {})
  })

  afterEach(() => testApp.afterEach())

  async function mount(answer, props) {
    testApp.mock.onGet(URL_).reply(...answer)
    const wrapper = await testApp.mount(LabibLogin, { props })
    await flushPromises()
    return wrapper.find('[data-test="labib-login"]')
  }

  test('remembers where the person was going', async () => {
    const button = await mount(
      [200, { sign_in_url: 'https://run.labib.bot/jadawel' }],
      { original: '/page/4' }
    )
    expect(button.attributes('href')).toBe(
      'https://run.labib.bot/jadawel?next=%2Fpage%2F4'
    )
  })

  test.each([[[200, { sign_in_url: null }]], [[500, {}]]])(
    'is not there otherwise (%#)',
    async (answer) => {
      expect((await mount(answer)).exists()).toBe(false)
    }
  )
})
