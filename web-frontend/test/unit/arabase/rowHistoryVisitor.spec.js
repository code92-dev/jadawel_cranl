import { shallowMount } from '@vue/test-utils'
import RowHistoryEntry from '@jadawel/modules/database/components/row/RowHistoryEntry'

describe('who changed a row', () => {
  const show = (user) =>
    shallowMount(RowHistoryEntry, {
      props: {
        workspaceId: 1,
        fields: [],
        entry: {
          user,
          action_type: 'update_rows',
          action_command_type: 'DO',
          timestamp: '2026-01-31T10:00:00Z',
          before: {},
          after: {},
          fields_metadata: {},
        },
      },
      global: {
        mocks: {
          $t: (key) => key,
          $store: {
            getters: {
              'auth/getUserObject': { id: 1 },
              'workspace/getAll': [],
            },
          },
        },
      },
    })
      .find('.row-history-entry__name')
      .text()

  test.each([
    [{ id: null, name: 'Anonymous' }, 'rowHistorySidebar.anonymous'],
    [{ id: 1, name: 'Sara' }, 'rowHistorySidebar.you'],
    [{ id: 2, name: 'Anonymous' }, 'Anonymous'],
  ])('%o is shown as %s', (user, name) => {
    expect(show(user)).toBe(`${name} rowHistorySidebar.updated`)
  })
})
