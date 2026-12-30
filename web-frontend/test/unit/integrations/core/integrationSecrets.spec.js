import flushPromises from 'flush-promises'

import SMTPForm from '@jadawel/modules/integrations/core/components/integrations/SMTPForm'
import SlackBotForm from '@jadawel/modules/integrations/slack/components/integrations/SlackBotForm'
import AIForm from '@jadawel/modules/integrations/ai/components/integrations/AIForm'
import { TestApp } from '@jadawel/test/helpers/testApp'

// The API never returns a secret, only whether one is saved.
describe('Integration forms with a saved secret', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  async function mountForm(component, defaultValues) {
    const wrapper = await testApp.mount(component, {
      props: { application: { id: 1, workspace: { id: 1 } }, defaultValues },
    })
    await flushPromises()
    return wrapper
  }

  async function submit(wrapper) {
    const before = (wrapper.emitted('submitted') || []).length
    await wrapper.vm.submit()
    await flushPromises()
    const emitted = wrapper.emitted('submitted') || []
    return emitted.length > before ? emitted.at(-1)[0] : null
  }

  describe('SMTP', () => {
    const smtp = {
      host: 'smtp.example.com',
      port: 587,
      use_tls: true,
      username: 'me',
      has_password: true,
    }

    test('keeps the password unless a new one is typed', async () => {
      const wrapper = await mountForm(SMTPForm, smtp)
      const password = wrapper.findAll('.form-input__input').at(3)
      expect(password.element.value).toBe('')
      expect(password.attributes('placeholder')).toBe(
        'smtpForm.passwordKeepPlaceholder'
      )
      expect(await submit(wrapper)).not.toHaveProperty('password')

      await password.setValue('new')
      expect((await submit(wrapper)).password).toBe('new')
    })

    test('needs the password again for another server', async () => {
      const wrapper = await mountForm(SMTPForm, smtp)
      const inputs = wrapper.findAll('.form-input__input')
      await inputs.at(0).setValue('smtp.other.com')
      expect(await submit(wrapper)).toBeNull()
      expect(wrapper.text()).toContain('smtpForm.passwordRequiredAgain')

      await inputs.at(3).setValue('new')
      expect(await submit(wrapper)).toMatchObject({
        host: 'smtp.other.com',
        password: 'new',
      })
    })

    test('clears the password together with the username', async () => {
      const wrapper = await mountForm(SMTPForm, smtp)
      await wrapper.findAll('.form-input__input').at(2).setValue('')
      expect(await submit(wrapper)).toMatchObject({
        password: null,
        has_password: false,
      })
    })

    test('works without a password', async () => {
      const wrapper = await mountForm(SMTPForm, {
        ...smtp,
        username: '',
        has_password: false,
      })
      const inputs = wrapper.findAll('.form-input__input')
      expect(inputs.at(3).attributes('placeholder')).toBe(
        'smtpForm.passwordPlaceholder'
      )
      await inputs.at(0).setValue('smtp.other.com')
      const values = await submit(wrapper)
      expect(values.host).toBe('smtp.other.com')
      expect(values).not.toHaveProperty('password')
    })
  })

  describe('Slack', () => {
    test('needs a token for a new integration', async () => {
      const wrapper = await mountForm(SlackBotForm, {})
      expect(await submit(wrapper)).toBeNull()
      await wrapper.find('.form-input__input').setValue('xoxb-1')
      expect(await submit(wrapper)).toEqual({
        token: 'xoxb-1',
        has_token: true,
      })
    })

    test('keeps the token unless a new one is typed', async () => {
      const wrapper = await mountForm(SlackBotForm, { has_token: true })
      const token = wrapper.find('.form-input__input')
      expect(token.attributes('type')).toBe('password')
      expect(token.attributes('placeholder')).toBe(
        'slackBotForm.tokenKeepPlaceholder'
      )
      expect(await submit(wrapper)).toEqual({})
      await token.setValue('xoxb-2')
      expect(await submit(wrapper)).toEqual({
        token: 'xoxb-2',
        has_token: true,
      })
    })

    test('the summary tells whether a token is saved', () => {
      const type = testApp._app.$registry.get('integration', 'slack_bot')
      expect(type.getSummary({ has_token: true })).toBe(
        'slackBotIntegrationType.slackBotSummary'
      )
      expect(type.getSummary({ has_token: false })).toBe(
        'slackBotIntegrationType.slackBotNoToken'
      )
    })
  })

  describe('AI', () => {
    const openai = {
      has_api_key: true,
      organization: '',
      base_url: 'https://ai.example.com/v1',
      models: ['a', 'b'],
    }

    // The settings of a provider are collapsed: key, organization, base URL, models.
    async function mountAIForm() {
      const wrapper = await mountForm(AIForm, { ai_settings: { openai } })
      await wrapper.find('a').trigger('click')
      return { wrapper, inputs: wrapper.findAll('.form-input__input') }
    }

    test('keeps the key while the server is the same', async () => {
      const { wrapper, inputs } = await mountAIForm()
      expect(inputs.at(0).attributes('placeholder')).toBe(
        'aiForm.apiKeyKeepPlaceholder'
      )
      const { ai_settings: settings } = await submit(wrapper)
      expect(settings.openai).toEqual({
        has_api_key: true,
        organization: '',
        base_url: 'https://ai.example.com/v1',
        models: ['a', 'b'],
      })

      await inputs.at(0).setValue('new')
      expect((await submit(wrapper)).ai_settings.openai.api_key).toBe('new')
    })

    test('needs the key again for another server', async () => {
      const { wrapper, inputs } = await mountAIForm()
      await inputs.at(2).setValue('https://other.com/v1')
      expect(await submit(wrapper)).toBeNull()

      await inputs.at(0).setValue('new')
      expect((await submit(wrapper)).ai_settings.openai).toMatchObject({
        base_url: 'https://other.com/v1',
        api_key: 'new',
      })
    })
  })
})
