import { TestApp } from '@jadawel/test/helpers/testApp'

// The API docs render the description with `v-html`.
describe('select option names in the API docs', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(() => {
    testApp.afterEach()
  })

  test.each(['single_select', 'multiple_select'])(
    'are shown as text for %s',
    (type) => {
      const name = '<img src=x onerror="alert(1)"> & co'
      const element = document.createElement('div')
      element.innerHTML = testApp._app.$registry
        .get('field', type)
        .getDocsDescription({
          type,
          select_options: [{ id: 5, value: name, color: 'blue"><b>x</b>' }],
        })

      expect(element.querySelector('img')).toBeNull()
      expect(element.querySelector('b')).toBeNull()
      expect(
        element.querySelector('.select-options-listing__value').textContent
      ).toBe(name)
      expect(
        element.querySelector('.select-options-listing__id').textContent
      ).toBe('5')
    }
  )
})
