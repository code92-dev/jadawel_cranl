import { mountSuspended } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import TextElement from '@jadawel/modules/builder/components/elements/components/TextElement.vue'

enableAutoUnmount(afterEach)

// A formula holding exactly this text, control characters included.
const literal = (value) =>
  `"${value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`

describe('TextElement markdown', () => {
  const mountMarkdown = (markdown, mode = 'preview') => {
    const builder = { id: 7, theme: {} }
    const page = {}
    return mountSuspended(TextElement, {
      props: {
        element: {
          id: 1,
          type: 'text',
          format: 'markdown',
          value: { formula: literal(markdown) },
          styles: {},
        },
      },
      global: {
        provide: {
          workspace: {},
          builder,
          currentPage: page,
          elementPage: page,
          mode,
          applicationContext: { builder, page, mode },
        },
      },
    })
  }

  const payload = '<img src=x onerror=alert(1)></code><script>alert(1)</script>'

  test.each([
    ['fenced code', `\`\`\`\n${payload}\n\`\`\``],
    ['fenced code language', `\`\`\`"><img/src=x/onerror=alert(1)>\nx\n\`\`\``],
    ['inline code', `\`${payload}\``],
    ['indented code', `    ${payload}`],
    ['raw HTML', payload],
    ['table cell', `| a |\n| - |\n| \`${payload}\` ${payload} |`],
    ['image alt', `![" onerror="alert(1)](https://example.com/a.png)`],
    ['link title', `[a](https://example.com '" onclick="alert(1)')`],
  ])('keeps HTML in %s inert', async (_name, markdown) => {
    const wrapper = await mountMarkdown(markdown)
    const root = wrapper.get('.markdown').element
    expect(root.querySelector('script')).toBeNull()
    expect(root.querySelector('[onerror], [onclick]')).toBeNull()
  })

  test('shows code literally', async () => {
    const wrapper = await mountMarkdown('```\na < b && "c"\n```\n\n`<b>x</b>`')
    expect(wrapper.get('code.ab-code pre').text()).toBe('a < b && "c"')
    expect(wrapper.get('code.ab-code--inline').text()).toBe('<b>x</b>')
  })

  test.each([
    'javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    '<java\tscript:alert(1)>',
    'java&Tab;script:alert(1)',
    '&#1;javascript:alert(1)',
    'data:text/html,x',
  ])('does not make a script link of %j', async (url) => {
    const wrapper = await mountMarkdown(`[a](${url}) ![b](${url})`)
    for (const node of wrapper.element.querySelectorAll('a, img')) {
      expect(['http:', 'https:']).toContain(
        new URL(node.getAttribute('href') ?? node.src, 'https://a.example')
          .protocol
      )
    }
  })

  test('keeps normal links working', async () => {
    const wrapper = await mountMarkdown(
      '[in](/about) [out](https://example.com) [mail](mailto:a@example.com)'
    )
    expect(
      wrapper.findAll('a.ab-link').map((link) => link.attributes('href'))
    ).toEqual([
      '/builder/7/preview/about',
      'https://example.com',
      'mailto:a@example.com',
    ])
  })
})
