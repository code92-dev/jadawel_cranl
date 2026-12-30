import flushPromises from 'flush-promises'

import McpConnections from '@jadawel/modules/arabase/mcp/components/McpConnections'
import McpToolPicker from '@jadawel/modules/arabase/mcp/components/McpToolPicker'
import { TestApp } from '@jadawel/test/helpers/testApp'

const LIST = '/arabase/mcp/connections/'

const tools = [
  {
    name: 'list_tables',
    title: 'List tables',
    group: 'database_read',
    read_only: true,
    destructive: false,
  },
  {
    name: 'update_rows',
    title: 'Change rows',
    group: 'database_edit',
    read_only: false,
    destructive: true,
  },
  {
    name: 'delete_rows',
    title: 'Delete rows',
    group: 'database_delete',
    read_only: false,
    destructive: true,
  },
]

const connection = {
  id: 9,
  client_name: 'Labib',
  verified_host: null,
  workspace_id: 1,
  workspace_name: 'Sales',
  allowed_tools: ['list_tables'],
  created: '2026-08-01T10:00:00Z',
  signed_out: false,
  protected_field_count: 0,
  lifecycle_status: 'active',
  safe_reason_code: '',
}

const listed = (connections) => ({
  mcp_url: 'https://jadawel.example/mcp',
  connections,
  tools,
})

describe('Connected assistants', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
  })

  afterEach(() => testApp.afterEach())

  async function mount(connections) {
    testApp.mock.onGet(LIST).reply(200, listed(connections))
    const wrapper = await testApp.mount(McpConnections, {
      props: { applications: [] },
    })
    await flushPromises()
    return wrapper
  }

  const get = (wrapper, name) => wrapper.find(`[data-test="${name}"]`)

  test('shows the shared address and what each app can do', async () => {
    const wrapper = await mount([
      connection,
      { ...connection, id: 10, signed_out: true, protected_field_count: 3 },
    ])
    expect(get(wrapper, 'mcp-address').text()).toBe(
      'https://jadawel.example/mcp'
    )
    expect(get(wrapper, 'mcp-protected-count-9').text()).toBe(
      'mcpConnections.nothingProtected'
    )
    expect(get(wrapper, 'mcp-protected-count-10').text()).toContain('3')
    expect(get(wrapper, 'mcp-signed-out-9').exists()).toBe(false)
    expect(get(wrapper, 'mcp-signed-out-10').exists()).toBe(true)
  })

  test('offers a viewer only the tools that read', async () => {
    const wrapper = await mount([
      {
        ...connection,
        read_only: true,
        allowed_tools: ['list_tables', 'update_rows'],
      },
    ])
    await get(wrapper, 'mcp-edit-tools-9').trigger('click')
    const picker = wrapper.findComponent(McpToolPicker)
    expect(picker.props('tools').map((tool) => tool.name)).toEqual([
      'list_tables',
    ])
    expect(picker.props('modelValue')).toEqual(['list_tables'])
  })

  test('disconnects only after a confirmation', async () => {
    const wrapper = await mount([connection])
    testApp.mock.onDelete(`${LIST}9/`).reply(204)

    await get(wrapper, 'mcp-disconnect-9').trigger('click')
    expect(testApp.mock.history.delete).toHaveLength(0)

    await get(wrapper, 'mcp-confirm-disconnect-9').trigger('click')
    await flushPromises()
    expect(testApp.mock.history.delete).toHaveLength(1)
    expect(get(wrapper, 'mcp-connection-9').exists()).toBe(false)
    expect(get(wrapper, 'mcp-no-connections').exists()).toBe(true)
  })

  test('changes the tools, but never to none', async () => {
    const wrapper = await mount([connection])
    await get(wrapper, 'mcp-edit-tools-9').trigger('click')
    const picker = wrapper.findComponent(McpToolPicker)
    expect(picker.props('modelValue')).toEqual(['list_tables'])

    await get(wrapper, 'mcp-tools-none').trigger('click')
    expect(
      get(wrapper, 'mcp-save-tools-9').attributes('disabled')
    ).toBeDefined()

    await get(wrapper, 'mcp-tools-all').trigger('click')
    const all = tools.map((tool) => tool.name)
    testApp.mock
      .onPatch(`${LIST}9/`)
      .reply(200, { ...connection, allowed_tools: all })
    await get(wrapper, 'mcp-save-tools-9').trigger('click')
    await flushPromises()
    expect(JSON.parse(testApp.mock.history.patch[0].data)).toEqual({
      allowed_tools: all,
    })
    expect(wrapper.vm.connections[0].allowed_tools).toEqual(all)
    expect(wrapper.findComponent(McpToolPicker).exists()).toBe(false)
  })

  test('edits the protected fields of the connection and loads its new state', async () => {
    const wrapper = await mount([connection])
    testApp.mock
      .onGet('/arabase/mcp/endpoints/9/protection-policy/')
      .reply(200, {
        endpoint_id: 9,
        revision: 1,
        lifecycle_status: 'active',
        fields: [],
      })
    await get(wrapper, 'mcp-edit-protection-9').trigger('click')
    await flushPromises()
    const editor = wrapper.findComponent({ name: 'McpProtectionPolicyEditor' })
    expect(editor.props('endpoint').workspace_id).toBe(1)

    testApp.mock
      .onGet(LIST)
      .reply(200, listed([{ ...connection, protected_field_count: 1 }]))
    editor.vm.$emit('saved', {})
    await flushPromises()
    expect(get(wrapper, 'mcp-protected-count-9').text()).toContain('1')
  })

  test('offers another try when the list cannot be loaded', async () => {
    testApp.dontFailOnErrorResponses()
    testApp.mock.onGet(LIST).reply(500)
    const wrapper = await testApp.mount(McpConnections, {
      props: { applications: [] },
    })
    await flushPromises()
    expect(get(wrapper, 'mcp-connections-failed').exists()).toBe(true)
  })

  test('a whole group is chosen at once and tools that delete are marked', async () => {
    const wrapper = await testApp.mount(McpToolPicker, {
      props: { tools, modelValue: ['list_tables'] },
    })
    wrapper
      .findAllComponents({ name: 'Checkbox' })
      .find(
        (box) =>
          box.attributes('data-test') === 'mcp-tools-group-toggle-database_edit'
      )
      .vm.$emit('update:modelValue', true)
    expect(wrapper.emitted('update:modelValue').at(-1)).toEqual([
      ['list_tables', 'update_rows'],
    ])
    expect(get(wrapper, 'mcp-tool-badge-delete_rows').text()).toBe(
      'mcpToolPicker.deletes'
    )
    expect(get(wrapper, 'mcp-tool-badge-list_tables').exists()).toBe(false)

    await get(wrapper, 'mcp-tools-read-only').trigger('click')
    expect(wrapper.emitted('update:modelValue').at(-1)).toEqual([
      ['list_tables'],
    ])
  })
})
