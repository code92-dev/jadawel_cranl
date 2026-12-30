import flushPromises from 'flush-promises'

import McpRecentChanges from '@jadawel/modules/arabase/mcp/components/McpRecentChanges'
import { TestApp } from '@jadawel/test/helpers/testApp'
import ar from '@jadawel/modules/arabase/locales/ar.json'
import en from '@jadawel/modules/arabase/locales/en.json'

const URL = '/arabase/mcp/endpoints/9/changes/'

const change = {
  id: 'c1',
  created_on: '2026-08-01T10:00:00Z',
  undone: false,
  can_undo: true,
  can_redo: false,
  actions: [
    { change: 'create_rows', table_id: 1, table_name: 'Orders', row_count: 3 },
  ],
}

const untracked = {
  ...change,
  id: 'c2',
  can_undo: false,
  actions: [
    {
      change: 'mcp_change_without_undo',
      tool: 'update_rows',
    },
  ],
}

describe('Recent changes of an assistant', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(() => testApp.afterEach())

  async function mount(changes, readOnly = false) {
    testApp.mock.onGet(URL).reply(200, { changes })
    const wrapper = await testApp.mount(McpRecentChanges, {
      props: { endpointId: 9, readOnly },
    })
    await flushPromises()
    return wrapper
  }

  const get = (wrapper, name) => wrapper.find(`[data-test="${name}"]`)

  test('lists the changes and offers only what is possible', async () => {
    const wrapper = await mount([change, untracked])
    expect(get(wrapper, 'mcp-change-c1').text()).toContain('Orders')
    expect(get(wrapper, 'mcp-replay-c1').text()).toBe('mcpRecentChanges.undo')
    expect(get(wrapper, 'mcp-replay-c2').exists()).toBe(false)
    expect(get(wrapper, 'mcp-change-c2').text()).toContain(
      'mcpToolPicker.names.update_rows'
    )
    expect(get(wrapper, 'mcp-change-c2').text()).toContain(
      'mcpRecentChanges.cannotUndo'
    )
  })

  test('offers no undo to somebody who only looks', async () => {
    const wrapper = await mount([change, untracked], true)
    expect(get(wrapper, 'mcp-change-c1').text()).toContain('Orders')
    expect(get(wrapper, 'mcp-replay-c1').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('mcpRecentChanges.cannotUndo')
  })

  test('says how many other changes came with it, apart from the name', async () => {
    const wrapper = await mount([
      { ...change, actions: Array(4).fill(change.actions[0]) },
    ])
    expect(get(wrapper, 'mcp-change-c1').text()).toContain(
      'Orders mcpRecentChanges.more.'
    )
    // Arabic counts in six ways, of which zero can't happen here.
    expect(Object.keys(ar.mcpRecentChanges.more)).toEqual([
      'one',
      'two',
      'few',
      'many',
      'other',
    ])
  })

  test('undoes a change and then offers to redo it', async () => {
    const wrapper = await mount([change])
    testApp.mock.onPost(URL).reply(200, {
      status: 'undone',
      changes: [{ ...change, undone: true, can_undo: false, can_redo: true }],
    })
    await get(wrapper, 'mcp-replay-c1').trigger('click')
    await flushPromises()
    expect(JSON.parse(testApp.mock.history.post[0].data)).toEqual({
      change_id: 'c1',
      command: 'undo',
    })
    expect(get(wrapper, 'mcp-change-refused').exists()).toBe(false)

    await get(wrapper, 'mcp-replay-c1').trigger('click')
    await flushPromises()
    expect(JSON.parse(testApp.mock.history.post[1].data).command).toBe('redo')
  })

  test('says why a change was left as it is', async () => {
    const wrapper = await mount([change])
    testApp.mock.onPost(URL).reply(200, {
      status: 'refused',
      reason: 'changed_since',
      changes: [change],
    })
    await get(wrapper, 'mcp-replay-c1').trigger('click')
    await flushPromises()
    expect(get(wrapper, 'mcp-change-refused').text()).toContain(
      'mcpRecentChanges.refused.changed_since'
    )
    expect(en.mcpRecentChanges.refused.changed_since).toBeTruthy()
  })

  test('shows an empty list and a failed load', async () => {
    expect(get(await mount([]), 'mcp-no-changes').exists()).toBe(true)
    testApp.mock.reset()
    testApp.mock.onGet(URL).reply(500)
    const wrapper = await testApp.mount(McpRecentChanges, {
      props: { endpointId: 9 },
    })
    await flushPromises()
    expect(get(wrapper, 'mcp-changes-failed').exists()).toBe(true)
  })
})
