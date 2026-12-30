/** The example app a person can put in an empty page. */
export default (client) => ({
  /** Resolves to the tables that were made for it. */
  create(viewId, language) {
    return client.post(`/arabase/pages/${viewId}/starter/`, { language })
  },
})
