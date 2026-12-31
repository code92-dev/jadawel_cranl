import flushPromises from 'flush-promises'

import PasswordSettings from '@jadawel/modules/core/components/settings/PasswordSettings.vue'
import { TestApp } from '@jadawel/test/helpers/testApp'

describe('the password of an account made through Labib', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  function open(isSet) {
    testApp.store.commit('auth/SET_ADDITIONAL_DATA', {
      arabase_password: { is_set: isSet },
    })
    return testApp.mount(PasswordSettings, {})
  }

  test('sets a first one without asking for an old one', async () => {
    testApp.mock.onPost('/user/change-password/').reply(204)
    const wrapper = await open(false)
    const fields = wrapper.findAll('input[type="password"]')
    expect(fields).toHaveLength(2)
    expect(wrapper.text()).toContain('passwordSettings.firstTitle')
    for (const field of fields) {
      await field.setValue('first-password-1')
    }
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    const [request] = testApp.mock.history.post.filter(({ url }) =>
      url.includes('change-password')
    )
    expect(JSON.parse(request.data)).toEqual({
      old_password: '',
      new_password: 'first-password-1',
    })
  })

  test('asks everyone else for the old one', async () => {
    const wrapper = await open(true)
    expect(wrapper.findAll('input[type="password"]')).toHaveLength(3)
    expect(wrapper.text()).toContain('passwordSettings.title')
  })
})
