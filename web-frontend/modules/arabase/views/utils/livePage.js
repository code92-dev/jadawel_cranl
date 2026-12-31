const FEED_WAIT = 300

const PAGE_EVENTS = ['view_updated']
const FIELD_EVENTS = [
  'field_created',
  'field_restored',
  'field_updated',
  'field_deleted',
]
const ROW_EVENTS = ['rows_created', 'rows_updated', 'rows_deleted']

/**
 * Keeps a page that has an address of its own up to date while it is open: what an
 * assistant or someone else changes shows at once, as it does in the table.
 *
 * Core's own handlers look for the page in the stores of the selected table, which this
 * address does not have. So it listens to that table by itself.
 *
 * @param {object} realtime The app's realtime handler.
 * @param {object} page `viewId` and `tableId`.
 * @param {object} on `view(values)` when the page itself changed, `fields()` and
 *   `rows()` when what it is fed did. A run of row changes is told once.
 * @returns {Function} Stops listening.
 */
export function followPage(realtime, { viewId, tableId }, on) {
  let timer = null
  const later = () => {
    clearTimeout(timer)
    timer = setTimeout(on.rows, FEED_WAIT)
  }
  const handlers = [
    ...PAGE_EVENTS.map((type) => [
      type,
      (context, { view }) => view.id === viewId && on.view(view),
    ]),
    ...FIELD_EVENTS.map((type) => [
      type,
      (context, data) =>
        (data.field?.table_id ?? data.table_id) === tableId && on.fields(),
    ]),
    ...ROW_EVENTS.map((type) => [
      type,
      (context, data) => data.table_id === tableId && later(),
    ]),
  ]
  for (const [type, handler] of handlers) {
    realtime.registerEvent(type, handler)
  }
  const table = { table_id: tableId }
  realtime.connect()
  realtime.subscribe('table', table)

  return () => {
    clearTimeout(timer)
    realtime.unsubscribe('table', table)
    for (const [type, handler] of handlers) {
      realtime.events[type] = realtime.events[type].filter(
        (item) => item !== handler
      )
    }
  }
}
