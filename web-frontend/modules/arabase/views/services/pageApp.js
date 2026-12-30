/**
 * An interactive page's settings, approval and rows. Always as the signed-in
 * person; the server decides what they and the page may do.
 *
 * @param {string} document The digest of the document that is in the frame. The
 *   server refuses calls from any other than the approved one, so a window left
 *   open on older code gains nothing from a later approval.
 */
export default (client, document = null) => {
  const base = (viewId) => `/arabase/pages/${viewId}/app/`
  const rows = (viewId, table) => `${base(viewId)}tables/${table}/rows/`

  const config = { params: { document } }

  return {
    fetch(viewId) {
      return client.get(base(viewId))
    },
    /** `requestDigest` names exactly what the person was shown. */
    approve(viewId, { requestDigest }) {
      return client.post(`${base(viewId)}approve/`, {
        request_digest: requestDigest,
      })
    },
    withdraw(viewId) {
      return client.post(`${base(viewId)}withdraw/`)
    },
    listRows(viewId, table, query) {
      return client.post(`${rows(viewId, table)}list/`, query, config)
    },
    getRow(viewId, table, rowId) {
      return client.get(`${rows(viewId, table)}${rowId}/`, config)
    },
    createRow(viewId, table, { values, requestId }) {
      return client.post(
        rows(viewId, table),
        { values, request_id: requestId },
        config
      )
    },
    updateRow(viewId, table, rowId, { values, version, requestId }) {
      return client.patch(
        `${rows(viewId, table)}${rowId}/`,
        { values, version, request_id: requestId },
        config
      )
    },
  }
}
