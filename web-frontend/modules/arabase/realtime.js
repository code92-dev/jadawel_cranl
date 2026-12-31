export const registerRealtimeEvents = (realtime) => {
  /**
   * The tables of a guest, or what they may do in one, have changed. What is open
   * takes over the new permissions, and the guest is asked to reload the page, as
   * for a new role (`workspace/forceUpdateWorkspaceUser`).
   */
  realtime.registerEvent('table_access_updated', async ({ store }, data) => {
    const workspace = store.getters['workspace/get'](data.workspace_id)
    if (!workspace?._.permissionsLoaded) {
      return
    }
    try {
      await store.dispatch('workspace/forceFetchPermissions', workspace)
    } catch {
      // Reloading the page gets them.
    }
    if (workspace._.selected) {
      store.dispatch('toast/setPermissionsUpdated', true)
    }
  })
}
