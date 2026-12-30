import { flushPromises } from '@vue/test-utils'

import { TestApp } from '@jadawel/test/helpers/testApp'
import Login from '@jadawel/modules/core/components/auth/Login'
import PasswordLogin from '@jadawel/modules/core/components/auth/PasswordLogin'

const invitation = {
  id: 1,
  invited_by: 'Admin',
  workspace: 'Test workspace',
  email: 'user@example.com',
}

const encode = (value) => btoa(JSON.stringify(value)).replace(/=+$/, '')
const jwt = `${encode({ alg: 'none' })}.${encode({ user_id: 1 })}.x`
const session = {
  user: { id: 1, username: 'user@example.com', email_verified: false },
  access_token: jwt,
  refresh_token: jwt,
  user_session: 'session',
  language: 'en',
}

describe('Accepting an invitation while signing in', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
    testApp.store.commit('authProvider/SET_LOGIN_OPTIONS', { password: {} })
    testApp.mock.onGet('/settings/').reply(200, {})
    testApp.mock.onGet('_health/').reply(200)
    testApp.mock
      .onPost('/workspaces/invitations/1/accept/')
      .reply(200, { id: 2, name: 'Test workspace' })
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  const acceptRequests = () =>
    testApp.mock.history.post
      .filter(({ url }) => url === '/workspaces/invitations/1/accept/')
      .map(({ data }) => JSON.parse(data))

  const mountLogin = () =>
    testApp.mount(Login, {
      props: { invitation, redirectOnSuccess: false },
      route: '/login?workspaceInvitationToken=signed',
    })

  test('a password login sends the token from the invitation link', async () => {
    testApp.mock.onPost('/user/token-auth/').reply(200, session)
    const wrapper = await mountLogin()

    await wrapper.find('input[type="password"]').setValue('password')
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(acceptRequests()).toEqual([{ token: 'signed' }])
    expect(wrapper.emitted('success')).toHaveLength(1)
  })

  test('the invitation is accepted after the second factor', async () => {
    const wrapper = await mountLogin()

    wrapper
      .findComponent(PasswordLogin)
      .vm.$emit('two-factor-auth', 'totp', 'user@example.com', '2fa-token')
    await flushPromises()
    expect(acceptRequests()).toEqual([])

    testApp.authenticate(session.user)
    wrapper.findComponent({ name: 'TOTPLogin' }).vm.$emit('success')
    await flushPromises()

    expect(acceptRequests()).toEqual([{ token: 'signed' }])
    expect(wrapper.emitted('success')).toHaveLength(1)
  })
})
