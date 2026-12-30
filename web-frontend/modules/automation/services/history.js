export default (client) => {
  return {
    getWorkflowHistory(workflowId) {
      return client.get(`automation/workflows/${workflowId}/history/`, {
        params: { node_histories: false },
      })
    },
    getNodeHistories(workflowHistoryId, page) {
      return client.get(
        `automation/workflow_histories/${workflowHistoryId}/node_histories/`,
        { params: { page } }
      )
    },
    getNodeHistoryResult(nodeHistoryId) {
      return client.get(`automation/node_histories/${nodeHistoryId}/result/`)
    },
    cancelWorkflowHistory(workflowHistoryId) {
      return client.post(
        `automation/workflow_histories/${workflowHistoryId}/cancel/`
      )
    },
  }
}
