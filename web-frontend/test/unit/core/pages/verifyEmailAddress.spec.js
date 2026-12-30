import { TestApp } from '@jadawel/test/helpers/testApp'
import VerifyEmailAddress from '@jadawel/modules/core/pages/verifyEmailAddress.vue'

const encode = (value) => btoa(JSON.stringify(value)).replace(/=+$/, '')
const jwt = `${encode({ alg: 'none' })}.${encode({ user_id: 1 })}.x`

describe('Verify email address page', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
    testApp.mock.onGet('/settings/').reply(200, {})
  })

  afterEach(async () => {
    clearNuxtData('verify-email')
    await testApp.afterEach()
  })

  const mountPage = () =>
    testApp.mount(VerifyEmailAddress, { route: '/verify-email-address/token' })

  test('a user with two-factor authentication is not signed in', async () => {
    testApp.mock
      .onPost('/user/verify-email/')
      .reply(200, { email: 'user@example.com' })

    const wrapper = await mountPage()

    expect(wrapper.text()).toContain('verifyEmailAddress.confirmation')
    expect(wrapper.find('a').attributes('href')).toContain('/login')
    expect(testApp.store.getters['auth/isAuthenticated']).toBe(false)
  })

  test('a user without two-factor authentication is signed in', async () => {
    testApp.mock.onPost('/user/verify-email/').reply(200, {
      email: 'user@example.com',
      user: { id: 1, username: 'user@example.com' },
      access_token: jwt,
      refresh_token: jwt,
      user_session: 'session',
    })

    await mountPage()

    expect(testApp.store.getters['auth/isAuthenticated']).toBe(true)
  })
})
