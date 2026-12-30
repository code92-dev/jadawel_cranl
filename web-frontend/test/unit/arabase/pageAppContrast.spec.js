import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { compile } from 'sass'

/**
 * A person agrees to what the approval screen says, so all of it must be readable:
 * 4.5:1 (WCAG AA) on every background it can have there, and not smaller than 13px.
 */
describe('the approval screen of an interactive page', () => {
  const luminance = (color) => {
    const [r, g, b] = [1, 3, 5]
      .map((start) => parseInt(color.slice(start, start + 2), 16) / 255)
      .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const contrast = (a, b) => {
    const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y)
    return (light + 0.05) / (dark + 0.05)
  }

  const { css } = compile('modules/arabase/assets/scss/html_page_view.scss', {
    logger: { warn() {}, debug() {} },
    importers: [
      {
        findFileUrl: (url) =>
          url.startsWith('@jadawel/')
            ? pathToFileURL(resolve(url.replace('@jadawel/', '')))
            : null,
      },
    ],
  })
  const hex = (color) =>
    color === 'white' || color === '#fff' ? '#ffffff' : color
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .map(([, selector, body]) => ({
      selector: selector.trim(),
      color: hex(body.match(/(?:^|[\s;])color: (#?\w+)/)?.[1]),
      background: hex(body.match(/background(?:-color)?: (#\w+)/)?.[1]),
      size: body.match(/font-size: (\d+)px/)?.[1],
    }))
    .filter(({ selector }) => selector.includes('.page-app-approval'))
  const colored = rules.filter(({ color }) => color)

  test('every text and size is there to be checked', () => {
    expect(colored.length).toBeGreaterThan(8)
    expect(rules.filter(({ size }) => size).length).toBeGreaterThan(4)
  })

  test.each(colored.map((rule) => [rule.selector, rule]))(
    '%s is readable',
    (_selector, { color: text, background }) => {
      // White, and the yellow, red and disabled grey of the shared components.
      const under = background
        ? [background]
        : ['#ffffff', '#fffbf0', '#fff2f0', '#f4f7f2']
      for (const color of under) {
        expect(contrast(text, color)).toBeGreaterThanOrEqual(4.5)
      }
    }
  )

  test('no text is smaller than 13px', () => {
    const small = rules.filter(({ size }) => size && Number(size) < 13)
    expect(small).toEqual([])
  })
})
