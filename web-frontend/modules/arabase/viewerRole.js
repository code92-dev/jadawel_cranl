/**
 * Whether somebody only looks at a workspace, from the role the workspace carries.
 *
 * `$hasPermission` is the way to ask this. It only knows the workspace that is open
 * though, because the permissions of the others aren't loaded. A list of all of
 * somebody's workspaces, or a setting that belongs to one of them, uses this.
 */
export function isViewer(workspace) {
  return workspace?.permissions === 'VIEWER'
}
