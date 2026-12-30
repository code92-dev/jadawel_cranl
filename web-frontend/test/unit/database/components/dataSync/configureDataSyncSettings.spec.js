import { flushPromises } from '@vue/test-utils'
import { reactive } from 'vue'

import { TestApp } from '@jadawel/test/helpers/testApp'
import ConfigureDataSyncSettings from '@jadawel/modules/database/components/dataSync/ConfigureDataSyncSettings'

describe('ConfigureDataSyncSettings', () => {
  let testApp = null
  let mock = null

  const dataSync = {
    id: 42,
    type: 'postgresql',
    synced_properties: [],
    auto_add_new_properties: false,
    two_way_sync: false,
    postgresql_host: 'db.example.com',
    postgresql_username: 'reader',
    postgresql_port: 5432,
    postgresql_database: 'hr',
    postgresql_schema: 'public',
    postgresql_table: 'src_table',
    postgresql_sslmode: 'prefer',
  }

  beforeEach(() => {
    testApp = new TestApp()
    mock = testApp.mockServer.mock
    mock.onGet('/database/data-sync/42/').reply(200, dataSync)
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  const mountSettings = async () => {
    const wrapper = await testApp.mount(ConfigureDataSyncSettings, {
      propsData: {
        database: { id: 10, workspace: { id: 1 }, tables: [] },
        table: reactive({ id: 20, name: 'Synced', data_sync: { ...dataSync } }),
      },
    })
    await flushPromises()
    // Only save, so that no sync job has to be mocked.
    await wrapper
      .findAll('.checkbox')
      .find((c) => c.text().includes('syncTable'))
      .trigger('click')
    const button = (text) =>
      wrapper.findAll('button, a').find((b) => b.text().includes(text))
    return {
      wrapper,
      button,
      password: () => wrapper.find('input[type="password"]'),
      setHost: (value) => wrapper.findAll('input')[0].setValue(value),
      save: async () => {
        await button('action.save').trigger('click')
        await flushPromises()
      },
    }
  }

  test('asks for the password again when the connection changes', async () => {
    const { wrapper, password, setHost, save } = await mountSettings()
    mock.onPatch('/database/data-sync/42/').reply(200, dataSync)
    expect(password().exists()).toBe(false)

    await setHost('other.example.com')
    expect(password().exists()).toBe(true)
    expect(wrapper.text()).toContain('dataSyncType.credentialRequired')

    await save()
    expect(mock.history.patch).toHaveLength(0)

    await password().setValue('secret')
    await save()
    expect(mock.history.patch).toHaveLength(1)
    expect(JSON.parse(mock.history.patch[0].data)).toMatchObject({
      postgresql_host: 'other.example.com',
      postgresql_password: 'secret',
    })
  })

  test('does not ask for or send the password otherwise', async () => {
    const { button, password, setHost, save } = await mountSettings()
    mock.onPatch('/database/data-sync/42/').reply(200, dataSync)

    await setHost('other.example.com')
    await password().setValue('secret')
    await setHost('db.example.com')
    expect(password().exists()).toBe(false)

    await save()
    expect(mock.history.patch).toHaveLength(1)
    expect(JSON.parse(mock.history.patch[0].data)).not.toHaveProperty(
      'postgresql_password'
    )
    expect(button('action.hide')).toBeDefined()
  })

  test('keeps the form open when the API refuses the save', async () => {
    const { wrapper, button, save } = await mountSettings()
    mock.onPatch('/database/data-sync/42/').reply(400, {
      error: 'ERROR_DATA_SYNC_CREDENTIAL_REQUIRED',
      detail: 'The credential must be re-supplied.',
    })

    await save()

    expect(button('action.save')).toBeDefined()
    expect(button('action.hide')).toBeUndefined()
    expect(wrapper.text()).toContain('dataSyncType.credentialRequired')
  })
})
