import flushPromises from 'flush-promises'
import { vi } from 'vitest'

import {
  authenticatedUnlessError,
  decodeRequest,
  isSafeRedirect,
} from '@jadawel/modules/arabase/mcp/consent'
import McpAuthorize from '@jadawel/modules/arabase/pages/mcpAuthorize.vue'
import { TestApp } from '@jadawel/test/helpers/testApp'

const CONSENT = '/arabase/mcp/oauth/consent/'

const tool = (name, group, readOnly, destructive = false) => ({
  name,
  title: `Title of ${name}`,
  group,
  read_only: readOnly,
  destructive,
})

const consent = {
  client_name: 'Labib',
  verified_host: null,
  redirect_host: '127.0.0.1',
  loopback_only: true,
  workspaces: [
    { id: 1, name: 'New', connection: null },
    {
      id: 2,
      name: 'Connected',
      connection: {
        allowed_tools: ['create_rows'],
        protected_field_count: 2,
        protected_fields: [
          {
            id: 11,
            name: 'Phone',
            table_name: 'Clients',
            database_name: 'Sales',
          },
          { id: 12, name: null, table_name: null, database_name: null },
        ],
        paused: false,
      },
    },
    {
      id: 3,
      name: 'Open',
      connection: {
        allowed_tools: ['list_tables'],
        protected_field_count: 0,
        protected_fields: [],
        paused: false,
      },
    },
  ],
  tools: [
    tool('list_tables', 'database_read', true),
    tool('create_rows', 'database_edit', false),
    tool('delete_rows', 'database_delete', false, true),
  ],
  legacy_endpoint: null,
}

const onlyNew = { ...consent, workspaces: [consent.workspaces[0]] }

const query =
  'response_type=code&client_id=abc' +
  '&redirect_uri=http%3A%2F%2F127.0.0.1%3A33418%2Fcallback' +
  '&code_challenge=x-_y%2B~&state=s%C3%A9'
const request = Buffer.from(query).toString('base64url')

describe('MCP consent page', () => {
  let testApp = null

  beforeEach(() => {
    testApp = new TestApp()
    testApp.authenticate({ id: 1, username: 'me@example.com', preferences: {} })
    testApp.mock.onGet('/settings/').reply(200, {})
  })

  afterEach(async () => {
    vi.unstubAllGlobals()
    await testApp.afterEach()
  })

  function stubLocation() {
    const assign = vi.fn()
    vi.stubGlobal('location', { href: window.location.href, assign })
    return assign
  }

  async function open(data, route = `/mcp-authorize/${request}`) {
    if (data) {
      testApp.mock.onGet(CONSENT, { params: { query } }).reply(200, data)
    }
    const assign = stubLocation()
    const wrapper = await testApp.mount(McpAuthorize, { route })
    await flushPromises()
    return { wrapper, assign }
  }

  const get = (wrapper, name) => wrapper.find(`[data-test="${name}"]`)
  const allowDisabled = (wrapper) =>
    get(wrapper, 'mcp-allow').attributes('disabled') !== undefined
  const confirm = (wrapper, name) =>
    wrapper
      .findAllComponents({ name: 'Checkbox' })
      .find((box) => box.attributes('data-test') === name)
      .vm.$emit('update:modelValue', true)
  const confirmExposure = (wrapper) => confirm(wrapper, 'mcp-confirm-exposure')
  const sent = () => JSON.parse(testApp.mock.history.post.at(-1).data)

  test('a new connection starts with reading only and says nothing is protected', async () => {
    const { wrapper, assign } = await open(onlyNew)

    expect(get(wrapper, 'mcp-unverified').exists()).toBe(true)
    expect(get(wrapper, 'mcp-loopback').exists()).toBe(true)
    expect(get(wrapper, 'mcp-exposure').text()).toContain(
      'mcpAuthorize.exposure'
    )
    expect(allowDisabled(wrapper)).toBe(true)

    confirmExposure(wrapper)
    await flushPromises()
    expect(allowDisabled(wrapper)).toBe(false)

    testApp.mock
      .onPost(CONSENT)
      .reply(200, { redirect_url: 'http://127.0.0.1:33418/callback?code=1' })
    await get(wrapper, 'mcp-allow').trigger('click')
    await flushPromises()

    expect(sent()).toEqual({
      query,
      allow: true,
      workspace_id: 1,
      tools: ['list_tables'],
      protected_field_ids: [],
      confirm_empty_policy: true,
      confirm_resume: false,
    })
    expect(assign).toHaveBeenCalledWith(
      'http://127.0.0.1:33418/callback?code=1'
    )
  })

  test('a viewer can only let an app read', async () => {
    const { wrapper } = await open({
      ...consent,
      workspaces: [{ ...consent.workspaces[1], read_only: true }],
    })
    const picker = wrapper.findComponent({ name: 'McpToolPicker' })
    expect(picker.props('tools').map(({ name }) => name)).toEqual([
      'list_tables',
    ])
    // What the connection had from before is no longer offered or sent.
    expect(picker.props('modelValue')).toEqual([])
  })

  test('protecting a field replaces the confirmation', async () => {
    const { wrapper } = await open(onlyNew)
    testApp.mock.onGet('/applications/workspace/1/').reply(200, [
      {
        id: 5,
        type: 'database',
        name: 'Sales',
        workspace: { id: 1 },
        tables: [{ id: 7, name: 'Clients' }],
      },
    ])
    await get(wrapper, 'mcp-choose-fields').trigger('click')
    await flushPromises()

    const selector = wrapper.findComponent({
      name: 'McpProtectionFieldSelector',
    })
    expect(selector.props('databases')).toHaveLength(1)
    selector.vm.$emit('update:modelValue', [{ id: 11, name: 'Phone' }])
    await flushPromises()

    expect(get(wrapper, 'mcp-exposure').exists()).toBe(false)
    expect(allowDisabled(wrapper)).toBe(false)

    selector.vm.$emit('status', { loading: false, error: true })
    await flushPromises()
    expect(allowDisabled(wrapper)).toBe(true)
    selector.vm.$emit('status', { loading: false, error: false })
    await flushPromises()

    testApp.mock.onPost(CONSENT).reply(200, { redirect_url: 'labib://done' })
    await get(wrapper, 'mcp-allow').trigger('click')
    await flushPromises()
    expect(sent()).toMatchObject({
      protected_field_ids: [11],
      confirm_empty_policy: false,
    })
  })

  test('signing in again keeps the workspace, tools and protected fields', async () => {
    const { wrapper } = await open(consent)

    expect(get(wrapper, 'mcp-protection-kept').text()).toContain('2')
    const names = get(wrapper, 'mcp-protected-fields').findAll('li')
    expect(names[0].text()).toContain('Phone')
    expect(names[0].text()).toContain('Clients')
    expect(names[1].text()).toBe('mcpAuthorize.hiddenField')
    expect(get(wrapper, 'mcp-paused').exists()).toBe(false)
    expect(get(wrapper, 'mcp-exposure').exists()).toBe(false)

    testApp.mock.onPost(CONSENT).reply(200, { redirect_url: 'labib://done' })
    await get(wrapper, 'mcp-allow').trigger('click')
    await flushPromises()
    expect(sent()).toMatchObject({
      workspace_id: 2,
      tools: ['create_rows'],
      protected_field_ids: null,
      confirm_empty_policy: false,
    })
  })

  test('a paused connection is only turned on again when that is confirmed', async () => {
    const [, connected] = consent.workspaces
    const { wrapper } = await open({
      ...consent,
      workspaces: [
        { ...connected, connection: { ...connected.connection, paused: true } },
      ],
    })
    expect(get(wrapper, 'mcp-paused').text()).toContain('mcpAuthorize.paused')
    expect(allowDisabled(wrapper)).toBe(true)

    confirm(wrapper, 'mcp-confirm-resume')
    await flushPromises()
    expect(allowDisabled(wrapper)).toBe(false)
    testApp.mock.onPost(CONSENT).reply(200, { redirect_url: 'labib://done' })
    await get(wrapper, 'mcp-allow').trigger('click')
    await flushPromises()
    expect(sent()).toMatchObject({ workspace_id: 2, confirm_resume: true })
  })

  test('a staff member signed in as someone else is told why it is refused', async () => {
    testApp.dontFailOnErrorResponses()
    testApp.mock
      .onGet(CONSENT, { params: { query } })
      .reply(403, { error: 'ERROR_MCP_CONSENT_IMPERSONATED', detail: '' })
    const { wrapper } = await open(null)
    expect(wrapper.text()).toContain('mcpAuthorize.impersonated')
    expect(get(wrapper, 'mcp-allow').exists()).toBe(false)
  })

  test('another workspace starts over with its own choices', async () => {
    const { wrapper } = await open(consent)
    const dropdown = wrapper.findComponent({ name: 'Dropdown' })

    dropdown.vm.$emit('update:modelValue', 1)
    await flushPromises()
    const picker = wrapper.findComponent({ name: 'McpToolPicker' })
    expect(picker.props('modelValue')).toEqual(['list_tables'])
    confirmExposure(wrapper)
    await flushPromises()
    expect(allowDisabled(wrapper)).toBe(false)

    // Already connected without protected fields: still said, still confirmed.
    dropdown.vm.$emit('update:modelValue', 3)
    await flushPromises()
    expect(get(wrapper, 'mcp-exposure').exists()).toBe(true)
    expect(allowDisabled(wrapper)).toBe(true)
  })

  test('refusing sends no choices', async () => {
    const { wrapper, assign } = await open(onlyNew)
    testApp.mock
      .onPost(CONSENT)
      .reply(200, { redirect_url: 'http://127.0.0.1/?error=access_denied' })
    await get(wrapper, 'mcp-deny').trigger('click')
    await flushPromises()
    expect(sent()).toEqual({ query, allow: false })
    expect(assign).toHaveBeenCalledOnce()
  })

  test('an old key address is only confirmed', async () => {
    const { wrapper } = await open({
      ...consent,
      workspaces: [],
      legacy_endpoint: { name: 'My key', workspace_name: 'New' },
    })
    expect(get(wrapper, 'mcp-legacy').exists()).toBe(true)
    testApp.mock.onPost(CONSENT).reply(200, { redirect_url: 'labib://done' })
    await get(wrapper, 'mcp-allow').trigger('click')
    await flushPromises()
    expect(sent()).toEqual({ query, allow: true })
  })

  test('without a workspace nothing can be allowed', async () => {
    const { wrapper } = await open({ ...consent, workspaces: [] })
    expect(get(wrapper, 'mcp-no-workspaces').exists()).toBe(true)
    expect(allowDisabled(wrapper)).toBe(true)
  })

  test('a changed connection is loaded again before a new answer', async () => {
    testApp.dontFailOnErrorResponses()
    const { wrapper, assign } = await open(onlyNew)
    confirmExposure(wrapper)
    await flushPromises()
    testApp.mock
      .onPost(CONSENT)
      .reply(409, { error: 'ERROR_MCP_CONNECTION_CHANGED', detail: '' })
    await get(wrapper, 'mcp-allow').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('mcpAuthorize.connectionChanged')
    expect(
      testApp.mock.history.get.filter((call) => call.url === CONSENT)
    ).toHaveLength(2)
    expect(allowDisabled(wrapper)).toBe(true)
    expect(assign).not.toHaveBeenCalled()
  })

  test('an address that runs a script is never opened', async () => {
    const { wrapper, assign } = await open(onlyNew)
    testApp.mock
      .onPost(CONSENT)

      .reply(200, { redirect_url: 'javascript:alert(1)' })
    await get(wrapper, 'mcp-deny').trigger('click')
    await flushPromises()
    expect(assign).not.toHaveBeenCalled()
    expect(isSafeRedirect('cursor://anysphere/callback')).toBe(true)
    expect(isSafeRedirect('not an address')).toBe(false)
  })

  test('nothing is asked or shown inside a frame', async () => {
    vi.stubGlobal('top', {})
    const { wrapper } = await open(onlyNew)
    expect(get(wrapper, 'mcp-framed').exists()).toBe(true)
    expect(get(wrapper, 'mcp-allow').exists()).toBe(false)
    expect(testApp.mock.history.get.some((call) => call.url === CONSENT)).toBe(
      false
    )
  })

  test('an error in the address is explained without its own words', async () => {
    const { wrapper } = await open(
      null,
      '/mcp-authorize?error=unknown_client&error_description=EVIL'
    )
    expect(wrapper.text()).toContain('mcpAuthorize.unknownClient')
    expect(wrapper.text()).not.toContain('EVIL')
    expect(get(wrapper, 'mcp-allow').exists()).toBe(false)
  })

  test('an unreadable request is refused', async () => {
    const { wrapper } = await open(null, '/mcp-authorize')
    expect(wrapper.text()).toContain('mcpAuthorize.invalidMessage')
    expect(decodeRequest(request)).toBe(query)
    expect(decodeRequest('a b')).toBe('')
    expect(decodeRequest('_w')).toBe('')
    expect(decodeRequest(undefined)).toBe('')
  })

  test('an error needs no login', () => {
    expect(
      authenticatedUnlessError({ query: { error: 'invalid_request' } })
    ).toBeUndefined()
  })
})
