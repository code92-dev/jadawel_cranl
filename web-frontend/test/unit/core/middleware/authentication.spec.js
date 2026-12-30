import middleware from '@jadawel/modules/core/middleware/authentication'
import { TestApp } from '@jadawel/test/helpers/testApp'

const cookies = vi.hoisted(() => ({
  setToken: vi.fn(),
  setUserSessionCookie: vi.fn(),
  getTokenIfEnoughTimeLeft: vi.fn(),
}))

vi.mock('@jadawel/modules/core/utils/auth', async (importOriginal) => ({
  ...(await importOriginal()),
  ...cookies,
}))

describe('authentication middleware', () => {
  let testApp
  let dispatch

  beforeEach(() => {
    testApp = new TestApp()
    Object.values(cookies).forEach((mock) => mock.mockReset())
    testApp.store.state.auth.authenticated = false
    dispatch = vi.spyOn(testApp.store, 'dispatch').mockResolvedValue()
  })

  afterEach(async () => {
    dispatch.mockRestore()
    await testApp.afterEach()
  })

  test('a link can not sign its visitor in', async () => {
    cookies.getTokenIfEnoughTimeLeft.mockResolvedValue(null)

    await middleware({ query: { token: 'attacker', user_session: 'attacker' } })

    expect(cookies.setToken).not.toHaveBeenCalled()
    expect(cookies.setUserSessionCookie).not.toHaveBeenCalled()
    expect(dispatch).not.toHaveBeenCalled()
  })

  test('a link does not replace the previous session', async () => {
    cookies.getTokenIfEnoughTimeLeft.mockResolvedValue('own')

    await middleware({ query: { token: 'attacker' } })

    expect(dispatch.mock.calls).toEqual([['auth/refresh', 'own']])
  })
})
