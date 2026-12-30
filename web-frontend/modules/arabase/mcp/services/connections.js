export default (client) => ({
  fetchConsent(query) {
    return client.get('/arabase/mcp/oauth/consent/', { params: { query } })
  },
  answerConsent(values) {
    return client.post('/arabase/mcp/oauth/consent/', values)
  },
  fetchAll() {
    return client.get('/arabase/mcp/connections/')
  },
  updateTools(connectionId, allowedTools) {
    return client.patch(`/arabase/mcp/connections/${connectionId}/`, {
      allowed_tools: allowedTools,
    })
  },
  disconnect(connectionId) {
    return client.delete(`/arabase/mcp/connections/${connectionId}/`)
  },
})
