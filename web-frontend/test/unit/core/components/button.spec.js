import { mountSuspended } from '@nuxt/test-utils/runtime'
import Button from '@jadawel/modules/core/components/Button'

describe('Button.vue link', () => {
  const mountLink = (href) =>
    mountSuspended(Button, {
      props: { tag: 'a', href },
      slots: { default: 'x' },
    })

  test.each([
    'https://example.com',
    'mailto:info@example.com',
    'slack://channel',
    '/relative/page.html',
    'example.com:8080/page',
  ])('links to %s', async (href) => {
    const wrapper = await mountLink(href)
    expect(wrapper.attributes('href')).toBe(href)
  })

  test.each([
    'javascript:alert(1)//.x',
    ' JavaScript:alert(1)//.x',
    'java\tscript:alert(1)//.x',
    'vbscript:msgbox(1)//.x',
    'data:text/html,<script>alert(1)</script>//.x',
  ])('does not link to %s', async (href) => {
    const wrapper = await mountLink(href)
    expect(wrapper.element.tagName).toBe('A')
    expect(wrapper.attributes('href')).toBeUndefined()
  })
})
