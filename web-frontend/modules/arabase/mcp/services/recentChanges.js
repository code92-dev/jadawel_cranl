export default (client) => ({
  fetch(endpointId) {
    return client.get(`/arabase/mcp/endpoints/${endpointId}/changes/`)
  },
  /** @param command `undo` or `redo` */
  replay(endpointId, changeId, command) {
    return client.post(`/arabase/mcp/endpoints/${endpointId}/changes/`, {
      change_id: changeId,
      command,
    })
  },
})
