import fs from 'fs'
import path from 'path'

import { ViewerRolePermissionManagerType } from '@jadawel/modules/arabase/permissions'
import { toolsToGive } from '@jadawel/modules/arabase/mcp/tools'
import { isViewer } from '@jadawel/modules/arabase/viewerRole'
import {
  ALLOWED,
  DENIED,
  viewerHasPermission,
} from '@jadawel/test/unit/arabase/viewer/viewerPermissions'

// Menus of the upstream product ask about these two, no server ever knew them.
const UNKNOWN_TO_THE_SERVER = [
  'automation.workflow.run_export',
  'builder.page.run_export',
]

function* sources(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name)
    if (entry.isDirectory()) {
      yield* sources(full)
    } else if (/\.(js|vue)$/.test(entry.name)) {
      yield fs.readFileSync(full, 'utf8')
    }
  }
}

describe('The viewer role in the interface', () => {
  const manager = new ViewerRolePermissionManagerType({ app: {} })

  test('refuses what the server did not list, and leaves the rest to others', () => {
    const permissions = { viewer_allowed_operations: ['database.table.read'] }
    expect(manager.getType()).toBe('viewer_role')
    expect(
      manager.hasPermission(permissions, 'database.table.read')
    ).toBeUndefined()
    expect(manager.hasPermission(permissions, 'something.new')).toBe(false)
  })

  test('has no opinion about anybody else', () => {
    expect(
      manager.hasPermission(null, 'database.table.create_row')
    ).toBeUndefined()
    expect(
      manager.hasPermission({}, 'database.table.create_row')
    ).toBeUndefined()
  })

  test('answers every question of the interface as the server does', () => {
    const asked = new Set()
    for (const source of sources(
      path.resolve(__dirname, '../../../../modules')
    )) {
      for (const match of source.matchAll(
        /hasPermission\(\s*(?:\/\/[^\n]*\s*)*'([a-z_.]+)'/gi
      )) {
        asked.add(match[1])
      }
    }
    expect(asked.size).toBeGreaterThan(60)

    const known = new Set([...ALLOWED, ...DENIED])
    expect([...asked].filter((name) => !known.has(name)).sort()).toEqual(
      UNKNOWN_TO_THE_SERVER
    )
    for (const name of asked) {
      expect([name, viewerHasPermission(name)]).toEqual([
        name,
        ALLOWED.includes(name),
      ])
    }
  })

  test('is known for a workspace that is not open', () => {
    expect(isViewer({ permissions: 'VIEWER' })).toBe(true)
    expect(isViewer({ permissions: 'MEMBER' })).toBe(false)
    expect(isViewer(undefined)).toBe(false)
  })

  test('leaves an assistant the tools that read', () => {
    const tools = [
      { name: 'list_tables', read_only: true },
      { name: 'create_rows', read_only: false },
    ]
    expect(toolsToGive(tools, true)).toEqual([tools[0]])
    expect(toolsToGive(tools, false)).toEqual(tools)
  })
})
