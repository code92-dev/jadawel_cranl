import flushPromises from 'flush-promises'

import { TestApp } from '@jadawel/test/helpers/testApp'
import RowEditFieldPassword from '@jadawel/modules/database/components/row/RowEditFieldPassword'

const PNG = { type: 'image/png', getAsFile: () => new File(['x'], 'x.png') }
const option = { id: 1, value: 'One', color: 'blue' }

/** What each type needs, and a text that it takes when it is pasted. */
const CELLS = {
  text: { value: 'old', text: 'new' },
  long_text: { value: 'old', text: 'new' },
  rich_text: {
    field: { type: 'long_text', long_text_enable_rich_text: true },
    value: 'old',
    text: 'new',
  },
  url: { value: 'https://old.example', text: 'https://new.example' },
  email: { value: 'old@example.com', text: 'new@example.com' },
  phone_number: { value: '123', text: '456' },
  number: {
    field: {
      number_decimal_places: 2,
      number_negative: true,
      number_separator: '',
      number_prefix: '',
      number_suffix: '',
    },
    value: '12.00',
    text: '777',
  },
  rating: {
    field: { max_value: 5, color: 'dark-orange', style: 'star' },
    value: 2,
    text: '4',
  },
  boolean: { value: false, text: 'true' },
  date: {
    field: {
      date_format: 'ISO',
      date_include_time: true,
      date_time_format: '24',
    },
    value: '2026-01-02T10:00:00Z',
    text: '2026-05-06 11:00',
  },
  duration: { field: { duration_format: 'h:mm' }, value: 3600, text: '5:00' },
  file: { value: [], text: 'x' },
  single_select: {
    field: { select_options: [option, { ...option, id: 2, value: 'Two' }] },
    value: option,
    text: 'Two',
  },
  multiple_select: {
    field: { select_options: [option, { ...option, id: 2, value: 'Two' }] },
    value: [option],
    text: 'Two',
  },
  multiple_collaborators: { value: [], text: 'a@example.com' },
  password: { value: true, text: 'secret' },
}

const KEYS = ['Delete', 'Backspace', '4', 'x', '+', 'Enter', 'F2']

describe('A cell that can only be read', () => {
  let testApp = null
  let wrapper = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  const mount = async (type, readOnly) => {
    const cell = CELLS[type]
    const field = {
      id: 1,
      name: type,
      type,
      primary: false,
      order: 0,
      _: { loading: false },
      ...cell.field,
    }
    const fieldType = testApp.getRegistry().get('field', field.type)
    wrapper = await testApp.mount(fieldType.getGridViewFieldComponent(field), {
      props: {
        field,
        value: cell.value,
        readOnly,
        selected: true,
        storePrefix: 'page/',
        workspaceId: 1,
        row: { id: 1, _: {} },
        allFieldsInTable: [field],
      },
      attachTo: document.body,
    })
    await flushPromises()
    return cell
  }

  const paste = async (text, items = []) => {
    const event = new Event('paste', { bubbles: true, cancelable: true })
    event.clipboardData = {
      types: text === null ? [] : ['text/plain'],
      items,
      getData: () => text ?? '',
    }
    document.body.dispatchEvent(event)
    await flushPromises()
  }

  const press = async (key) => {
    for (const name of ['keydown', 'keyup']) {
      document.body.dispatchEvent(
        new KeyboardEvent(name, { key, bubbles: true, cancelable: true })
      )
      await flushPromises()
    }
  }

  const changes = () => [
    ...(wrapper.emitted('update') || []),
    ...(wrapper.emitted('edit') || []),
  ]

  test.each(Object.keys(CELLS))('%s keeps its value', async (type) => {
    const { text } = await mount(type, true)
    const shown = wrapper.text()

    await paste(text)
    expect(wrapper.text()).toBe(shown)

    for (const key of KEYS) {
      await press(key)
      expect(wrapper.text()).toBe(shown)
    }

    await wrapper.trigger('dblclick')
    for (const element of wrapper.findAll('div, a, i')) {
      await element.trigger('click')
    }
    await flushPromises()
    expect(changes()).toEqual([])
    expect(wrapper.find('input, textarea').exists()).toBe(false)
  })

  test.each([true, false])(
    'password, read-only %s, has a link to change it only when that works',
    async (readOnly) => {
      await mount('password', readOnly)
      expect(wrapper.find('a').exists()).toBe(!readOnly)

      const row = await testApp.mount(RowEditFieldPassword, {
        props: {
          field: { id: 1, name: 'password', type: 'password' },
          value: true,
          readOnly,
          rowId: 1,
          workspaceId: 1,
        },
      })
      expect(row.text()).toContain('•')
      expect(row.find('a').exists()).toBe(!readOnly)
    }
  )

  test('file takes no dropped and no pasted picture', async () => {
    await mount('file', true)
    await wrapper.trigger('drop', { dataTransfer: { items: [PNG] } })
    await paste(null, [PNG])
    expect(changes()).toEqual([])
    expect(testApp.mock.history.post).toEqual([])
  })

  // Shows that the same step does change a cell that may be written.
  const PASTED = Object.keys(CELLS).filter(
    (type) => !['file', 'password', 'multiple_collaborators'].includes(type)
  )
  test.each(PASTED)(
    '%s takes what is pasted when it may be written',
    async (type) => {
      const { text } = await mount(type, false)
      await paste(text)
      expect(changes()).toHaveLength(1)
    }
  )

  test('number shows what is pasted while it is being written', async () => {
    await mount('number', false)
    await press('Enter')
    const event = new Event('paste', { bubbles: true, cancelable: true })
    event.clipboardData = { getData: () => '777' }
    wrapper.get('input').element.dispatchEvent(event)
    await flushPromises()
    expect(wrapper.get('input').element.value).toBe('777.00')
  })
})
