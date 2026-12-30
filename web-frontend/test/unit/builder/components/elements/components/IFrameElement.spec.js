import { mountSuspended } from '@nuxt/test-utils/runtime'
import { enableAutoUnmount } from '@vue/test-utils'
import IFrameElement from '@jadawel/modules/builder/components/elements/components/IFrameElement.vue'

enableAutoUnmount(afterEach)

const EDITOR_URL = 'https://editor.example.com'
const RESTRICTED = 'allow-scripts allow-forms allow-popups'
const JADAWEL_URL = `${RESTRICTED} allow-popups-to-escape-sandbox allow-modals allow-downloads`

// A formula holding exactly this text, control characters included.
const literal = (value) =>
  `"${value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`

describe('IFrameElement', () => {
  const config = () => useRuntimeConfig().public
  let original
  // What the core plugin says about the hostname serving this page.
  let pageIsWebFrontend

  beforeEach(() => {
    original = {
      url: config().publicWebFrontendUrl,
      extra: config().extraPublicWebFrontendHostnames,
    }
    config().publicWebFrontendUrl = EDITOR_URL
    config().extraPublicWebFrontendHostnames = ['studio.example.com']
    pageIsWebFrontend = false
  })

  afterEach(() => {
    config().publicWebFrontendUrl = original.url
    config().extraPublicWebFrontendHostnames = original.extra
  })

  const mountComponent = (mode, elementValues = {}, contextMode = mode) => {
    const page = {}
    const builder = { id: 1, theme: {} }
    return mountSuspended(IFrameElement, {
      props: {
        element: {
          id: 1,
          type: 'iframe',
          source_type: 'embed',
          embed: { formula: '"<script>parent.document.cookie</script>"' },
          height: 300,
          styles: {},
          ...elementValues,
        },
      },
      global: {
        mocks: { $isWebFrontendHostname: pageIsWebFrontend },
        provide: {
          workspace: {},
          builder,
          currentPage: page,
          elementPage: page,
          mode,
          applicationContext: { builder, page, mode: contextMode },
        },
      },
    })
  }

  const mountUrl = (url, mode = 'public') =>
    mountComponent(mode, {
      source_type: 'url',
      url: { formula: literal(url) },
    })

  const sandboxOf = (wrapper) =>
    wrapper.get('iframe').attributes('sandbox')?.split(' ')

  describe('embedded HTML', () => {
    test('only runs scripts in the editor', async () => {
      const wrapper = await mountComponent('editing')
      expect(sandboxOf(wrapper)).toEqual(['allow-scripts'])
    })

    test.each([
      ['preview', 'preview'],
      ['public', 'editing'],
    ])(
      'never gets the page origin in %s mode within the %s context',
      async (mode, contextMode) => {
        const wrapper = await mountComponent(mode, {}, contextMode)
        expect(wrapper.get('iframe').attributes('sandbox')).toBe(RESTRICTED)
      }
    )

    test.each([true, undefined])(
      'is sandboxed in public mode when the page hostname check says %s',
      async (value) => {
        pageIsWebFrontend = value
        const wrapper = await mountComponent('public')
        expect(wrapper.get('iframe').attributes('sandbox')).toBe(RESTRICTED)
      }
    )

    test.each([
      ['main', () => (config().publicWebFrontendUrl = window.location.origin)],
      [
        'main with another port',
        () =>
          (config().publicWebFrontendUrl = `http://${window.location.hostname}:65530`),
      ],
      [
        'additional',
        () =>
          (config().extraPublicWebFrontendHostnames = [
            window.location.hostname,
          ]),
      ],
      ['missing', () => (config().publicWebFrontendUrl = '')],
    ])(
      'is sandboxed in public mode with a matching %s frontend URL',
      async (_name, setup) => {
        setup()
        const wrapper = await mountComponent('public')
        expect(wrapper.get('iframe').attributes('sandbox')).toBe(RESTRICTED)
      }
    )

    test('keeps working as before in an app published on its own domain', async () => {
      const wrapper = await mountComponent('public')
      expect(wrapper.get('iframe').attributes('sandbox')).toBeUndefined()
      expect(wrapper.get('iframe').attributes('srcdoc')).toContain('<script>')
    })
  })

  describe('URL source', () => {
    test.each([
      'javascript:alert(1)',
      ' javascript:alert(1)',
      '\u0001javascript:alert(1)',
      'java\tscript:alert(1)',
      'java\nscript:alert(1)',
      'JavaScript:alert(1)',
      'data:text/html,<script>alert(1)</script>',
      'blob:https://editor.example.com/3f1c',
      'about:blank',
      'file:///etc/passwd',
      'https://',
    ])('does not load %j', async (url) => {
      const wrapper = await mountUrl(url)
      expect(wrapper.find('iframe').exists()).toBe(false)
      expect(wrapper.find('.iframe-element__empty').exists()).toBe(true)
    })

    test.each(['editing', 'preview', 'public'])(
      'lets an external site use its own origin in %s mode',
      async (mode) => {
        const url = 'https://www.google.com/maps/embed?pb=!1m18'
        const wrapper = await mountUrl(url, mode)
        expect(wrapper.get('iframe').attributes('src')).toBe(url)
        expect(sandboxOf(wrapper)).toEqual(
          expect.arrayContaining([
            ...RESTRICTED.split(' '),
            'allow-same-origin',
            'allow-popups-to-escape-sandbox',
          ])
        )
        expect(sandboxOf(wrapper)).not.toContain('allow-top-navigation')
      }
    )

    test.each([
      EDITOR_URL,
      `${EDITOR_URL}:65530/dashboard`,
      'http://EDITOR.example.com./dashboard',
      'https://studio.example.com:8443/embed',
      `${EDITOR_URL}/form/aB1-_x`,
      `${EDITOR_URL}/public/grid/aB1-_x`,
    ])('withholds the origin from Jadawel URL %s', async (url) => {
      const wrapper = await mountUrl(url)
      expect(wrapper.get('iframe').attributes('sandbox')).toBe(JADAWEL_URL)
    })

    test.each(['/dashboard', window.location.origin])(
      'withholds the origin from %s when Jadawel serves the page',
      async (url) => {
        pageIsWebFrontend = true
        const wrapper = await mountUrl(url, 'preview')
        expect(wrapper.get('iframe').attributes('sandbox')).toBe(JADAWEL_URL)
      }
    )

    // Chrome refuses to show a PDF in any sandboxed iframe.
    test.each([
      'https://files.example.net/user_files/lease.pdf?X-Amz-Signature=1',
      'https://files.example.net/get?name=lease.PDF&v=2',
      'https://files.example.net/get?type=application%2Fpdf',
      `https://files.example.net/1?disposition=${encodeURIComponent('inline; filename="a.pdf"')}`,
      `${EDITOR_URL}/media/user_files/aB1_0f9e.pdf`,
    ])('still shows the PDF %s', async (url) => {
      const wrapper = await mountUrl(url)
      expect(wrapper.get('iframe').attributes('sandbox')).toBeUndefined()
    })

    test.each([
      `${EDITOR_URL}/builder/1/preview/page.pdf`,
      `${EDITOR_URL}/media/user_files/..%2f..%2fdashboard.pdf`,
      `${EDITOR_URL}/media/user_files/../../dashboard.pdf`,
      `${EDITOR_URL}/media/user_files/page.html?x=.pdf`,
      `${EDITOR_URL}/form/a?type=application/pdf`,
    ])('does not take %s for an uploaded PDF', async (url) => {
      const wrapper = await mountUrl(url)
      expect(wrapper.get('iframe').attributes('sandbox')).toBe(JADAWEL_URL)
    })
  })

  // A browser applies `sandbox` when the iframe navigates, so changing it together
  // with the content of an existing iframe comes too late.
  test('starts a new iframe when the permissions change', async () => {
    const wrapper = await mountUrl('https://example.com/a.html', 'preview')
    const { element } = wrapper.props()
    const external = wrapper.get('iframe').element

    await wrapper.setProps({ element: { ...element, source_type: 'embed' } })

    expect(wrapper.get('iframe').attributes('sandbox')).toBe(RESTRICTED)
    expect(wrapper.get('iframe').element).not.toBe(external)
  })
})
