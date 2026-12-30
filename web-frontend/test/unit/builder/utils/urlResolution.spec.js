import { resolveFormula } from '@jadawel/modules/core/formula'
import resolveElementUrl from '@jadawel/modules/builder/utils/urlResolution'

describe('resolveElementUrl tests', () => {
  test('Should return empty resolvedContext with page navigation type where page is not found.', () => {
    const element = {
      navigation_type: 'page',
      navigate_to_page_id: 42,
    }
    const builder = { pages: [{ id: 1 }] }

    const result = resolveElementUrl(
      element,
      builder,
      builder.pages,
      resolveFormula,
      'preview'
    )
    expect(result).toEqual('')
  })
  test('Should return resolvedContext with page navigation type where page is found and has no params.', () => {
    const element = {
      navigation_type: 'page',
      navigate_to_page_id: 1,
      page_parameters: [],
    }
    const builder = {
      id: 123,
      pages: [{ id: 1, path: '/contact-us/', path_params: [] }],
    }

    const result = resolveElementUrl(
      element,
      builder,
      builder.pages,
      resolveFormula,
      'preview'
    )
    expect(result).toEqual('/builder/123/preview/contact-us/')
  })
  test('Should return resolvedContext with page navigation type where page is found and has params.', () => {
    const element = {
      navigation_type: 'page',
      navigate_to_page_id: 1,
      page_parameters: [{ name: 'id', value: { formula: "'10'" } }],
    }
    const builder = {
      id: 123,
      pages: [
        {
          id: 1,
          path: '/product/:id/',
          path_params: [{ name: 'id', type: 'numeric' }],
        },
      ],
    }

    const result = resolveElementUrl(
      element,
      builder,
      builder.pages,
      resolveFormula,
      'preview'
    )
    expect(result).toEqual('/builder/123/preview/product/10/')
  })
  test('Should return resolvedContext for external custom navigation type.', () => {
    const element = {
      navigation_type: 'custom',
      navigate_to_url: { formula: "'https://jadawl.site'" },
    }
    const builder = { pages: [] }

    const result = resolveElementUrl(
      element,
      builder,
      builder.pages,
      resolveFormula,
      'preview'
    )
    expect(result).toEqual('https://jadawl.site')
  })
  test('Should return resolvedContext for internal custom navigation type.', () => {
    const element = {
      navigation_type: 'custom',
      navigate_to_url: { formula: "'/contact/'" },
    }
    const builder = { id: 123, pages: [] }

    const result = resolveElementUrl(
      element,
      builder,
      builder.pages,
      resolveFormula,
      'preview'
    )
    expect(result).toEqual('/builder/123/preview/contact/')
  })
  test('Should return resolvedContext and ignore element page params when destination page params are removed', () => {
    const element = {
      navigation_type: 'page',
      navigate_to_page_id: 1,
      page_parameters: [{ name: 'id', value: { formula: '"10"' } }],
    }
    const builder = {
      id: 123,
      pages: [{ id: 1, path: '/products/', path_params: [] }], // Page parameters have been removed
    }
    const result = resolveElementUrl(
      element,
      builder,
      builder.pages,
      resolveFormula,
      'preview'
    )
    expect(result).toEqual('/builder/123/preview/products/')
  })

  describe('custom URL protocols', () => {
    // A formula holding exactly this text, control characters included.
    const resolve = (url, element = {}, mode = 'public') =>
      resolveElementUrl(
        {
          navigation_type: 'custom',
          navigate_to_url: { formula: `"${url}"` },
          ...element,
        },
        { id: 1, pages: [] },
        [],
        resolveFormula,
        mode
      )

    test.each([
      'javascript:alert(1)',
      ' javascript:alert(1)',
      '\n\t javascript:alert(1)',
      '\u0000javascript:alert(1)',
      '\u0001javascript:alert(1)',
      'java\tscript:alert(1)',
      'java\r\nscript:alert(1)',
      'javascript\t:alert(1)',
      'JaVaScRiPt:alert(1)',
      'data:text/html,x',
      'vbscript:x',
      'view-source:https://example.com',
    ])('blocks %j', (url) => {
      const withQuery = {
        query_parameters: [{ name: 'a', value: { formula: "'b'" } }],
      }
      expect(resolve(url)).toBe('')
      expect(resolve(url, {}, 'preview')).toBe('')
      expect(resolve(url, withQuery)).toBe('')
    })

    test.each([
      'https://example.com/a b',
      'HTTPS://example.com',
      'mailto:a@example.com',
      'tel:+966500000000',
      '/page?next=a:b',
      '#section',
      'example.com/page',
    ])('keeps %j', (url) => {
      expect(resolve(url)).toBe(url)
    })

    test('prefixes an internal URL with leading whitespace in preview', () => {
      expect(resolve(' /about', {}, 'preview')).toBe('/builder/1/preview/about')
    })
  })
})
