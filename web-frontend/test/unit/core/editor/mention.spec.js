import { parseMarkdown } from '@jadawel/modules/core/editor/markdown'

describe('mentions in a Markdown preview', () => {
  const render = (name) => {
    const container = document.createElement('div')
    container.innerHTML = parseMarkdown('ping @5', {
      workspaceUsers: [{ user_id: 5, name }],
    })
    return container
  }

  test.each([
    '<img src=x onerror=alert(1)>',
    '"><script>alert(1)</script>',
    '" onmouseover="alert(1)',
    "O'Brien & <b>Co</b>",
    'سارة محمد',
  ])('shows the display name %j as text', (name) => {
    const mention = render(name).querySelector('.rich-text-editor__mention')

    expect(mention.textContent).toBe(`@${name}`)
    expect(mention.getAttribute('data-label')).toBe(name)
    expect(mention.children).toHaveLength(0)
    expect(mention.getAttributeNames().sort()).toEqual([
      'class',
      'data-id',
      'data-label',
      'data-type',
    ])
  })
})
