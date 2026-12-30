import { TestApp } from '@jadawel/test/helpers/testApp'
import RowCardFieldURL from '@jadawel/modules/database/components/card/RowCardFieldURL'
import RowCardFieldLinkURL from '@jadawel/modules/database/components/card/RowCardFieldLinkURL'
import FunctionalGridViewFieldLinkURL from '@jadawel/modules/database/components/view/grid/fields/FunctionalGridViewFieldLinkURL'
import FunctionalFormulaLinkArrayItem from '@jadawel/modules/database/components/formula/array/FunctionalFormulaLinkArrayItem'

const UNSAFE = [
  'javascript:alert(1)//.x',
  'JavaScript://x.com/%0aalert(1)',
  'java\u0001script:alert(1)//.x',
  'vbscript:msgbox(1)//.x',
  'data:text/html,<script>alert(1)</script>//.x',
]
const SAFE = [
  'https://example.com',
  'example.com/page',
  'example.com:8080/page',
  'slack://channel',
]

// A cell value or a formula decides where these links go to.
describe('links made of a cell value', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(async () => await testApp.afterEach())

  describe.each([
    ['RowCardFieldLinkURL', RowCardFieldLinkURL],
    ['FunctionalGridViewFieldLinkURL', FunctionalGridViewFieldLinkURL],
    ['FunctionalFormulaLinkArrayItem', FunctionalFormulaLinkArrayItem],
  ])('%s', (name, component) => {
    const mount = (url) =>
      testApp.mount(component, {
        props: {
          value: { url, label: 'label' },
          ...(component.props.selected ? { selected: true } : {}),
        },
      })

    test.each(UNSAFE)('shows %j as text', async (url) => {
      const wrapper = await mount(url)
      expect(wrapper.find('a').exists()).toBe(false)
      expect(wrapper.text()).toBe('label')
    })

    test.each(SAFE)('links to %s', async (url) => {
      const wrapper = await mount(url)
      expect(wrapper.find('a').attributes('href')).toBe(url)
    })
  })

  test.each(UNSAFE)('RowCardFieldURL does not run %j', async (value) => {
    const wrapper = await testApp.mount(RowCardFieldURL, { props: { value } })
    expect(wrapper.find('a').attributes('href')).toBe(`https://${value}`)
    expect(wrapper.text()).toBe(value)
  })

  test.each([
    ['https://example.com', 'https://example.com'],
    ['example.com/page', 'https://example.com/page'],
  ])('RowCardFieldURL links %s to %s', async (value, href) => {
    const wrapper = await testApp.mount(RowCardFieldURL, { props: { value } })
    expect(wrapper.find('a').attributes('href')).toBe(href)
  })
})
