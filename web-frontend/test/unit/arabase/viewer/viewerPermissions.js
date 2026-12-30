import fs from 'fs'
import path from 'path'

import { ViewerRolePermissionManagerType } from '@jadawel/modules/arabase/permissions'

const source = fs.readFileSync(
  path.resolve(
    __dirname,
    '../../../../../backend/src/arabase/permissions/viewer_role.py'
  ),
  'utf8'
)

function operationsOf(name) {
  const list = source.match(
    new RegExp(`^${name}: [^=]*= frozenset\\(\\s*\\{([\\s\\S]*?)^    \\}`, 'm')
  )[1]
  return [...list.matchAll(/^\s+"([a-z_.]+)",/gm)].map((match) => match[1])
}

/** The lists of the server, so that a test can't drift away from them. */
export const ALLOWED = operationsOf('VIEWER_ALLOWED_OPERATIONS')
export const DENIED = operationsOf('VIEWER_DENIED_OPERATIONS')

const manager = new ViewerRolePermissionManagerType({ app: {} })

/** `$hasPermission` for a viewer, with what the server really sends them. */
export function viewerHasPermission(operation) {
  return (
    manager.hasPermission(
      { viewer_allowed_operations: ALLOWED },
      operation,
      {},
      1
    ) !== false
  )
}
