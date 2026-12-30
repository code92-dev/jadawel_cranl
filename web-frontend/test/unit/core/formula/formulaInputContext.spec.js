import { nextTick } from 'vue'
import { Editor } from '@tiptap/core'
import { Document } from '@tiptap/extension-document'
import { Text } from '@tiptap/extension-text'
import { ContextManagementExtension } from '@jadawel/modules/core/components/formula/extensions/ContextManagementExtension'
import { NodeSelectionExtension } from '@jadawel/modules/core/components/formula/extensions/NodeSelectionExtension'

/**
 * The list of data next to a formula input closes on a click outside of it. That click
 * can also remove the input itself: opening the history of a workflow replaces the
 * panel the input is in, before the click arrives at the body.
 */
describe('The context of a formula input', () => {
  let field = null
  let editor = null
  let errors = null

  const onError = (event) => {
    errors.push(event.error?.message)
    event.preventDefault()
  }

  beforeEach(() => {
    errors = []
    window.addEventListener('error', onError)
    const element = document.createElement('div')
    document.body.appendChild(element)
    field = {
      $el: element,
      $refs: {},
      $emit: () => {},
      $nextTick: nextTick,
      isFocused: false,
    }
    editor = new Editor({
      element,
      extensions: [
        Document.extend({ content: 'text*' }),
        Text,
        NodeSelectionExtension.configure({ vueComponent: field }),
        ContextManagementExtension.configure({ vueComponent: field }),
      ],
    })
  })

  afterEach(() => {
    editor.destroy()
    field.$el.remove()
    window.removeEventListener('error', onError)
  })

  const click = (element) => {
    element.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    element.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  }

  test('closes on a click outside of it', async () => {
    editor.commands.showContext()
    await nextTick()
    click(document.body)
    expect(field.isFocused).toBe(false)
  })

  test('leaves nothing behind when the click removes the input', async () => {
    // Focusing the input opens it, and so does the click that focused it.
    editor.commands.showContext()
    editor.commands.showContext()
    await nextTick()
    editor.commands.showContext()
    await nextTick()

    editor.destroy()
    click(document.body)

    expect(errors).toEqual([])
  })

  test('is not opened any more when the input is gone by then', async () => {
    const rejected = vi.fn()
    process.on('unhandledRejection', rejected)
    editor.commands.showContext()
    editor.destroy()
    await nextTick()
    click(document.body)
    await new Promise((resolve) => setTimeout(resolve))
    process.off('unhandledRejection', rejected)

    expect(rejected).not.toHaveBeenCalled()
    expect(errors).toEqual([])
  })
})
