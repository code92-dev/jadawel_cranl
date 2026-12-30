import FormViewSubmitted from '@jadawel/modules/database/components/view/form/FormViewSubmitted'
import { TestApp } from '@jadawel/test/helpers/testApp'

describe('What a visitor reads after submitting a form', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(() => testApp.afterEach())

  const mount = (props) =>
    testApp.mount(FormViewSubmitted, {
      props: {
        isRedirect: false,
        submitActionRedirectUrl: '',
        submitActionMessage: '',
        showLogo: false,
        ...props,
      },
    })

  test("the default message is in the visitor's language", async () => {
    const wrapper = await mount({})
    expect(wrapper.text()).toBe('formViewSubmitted.thanks')
  })

  test('the message of the form comes first', async () => {
    const wrapper = await mount({ submitActionMessage: 'See you!' })
    expect(wrapper.text()).toBe('See you!')
  })

  test('a redirect says where to', async () => {
    const wrapper = await mount({
      isRedirect: true,
      submitActionRedirectUrl: 'https://example.com/next',
    })
    expect(wrapper.text()).toContain('formViewSubmitted.thanks')
    expect(wrapper.text()).toContain('formViewSubmitted.redirecting')
    expect(wrapper.text()).toContain('https://example.com/next')
  })
})
