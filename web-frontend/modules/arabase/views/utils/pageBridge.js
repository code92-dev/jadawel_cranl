/**
 * The parent's end of the channel to a page's document.
 *
 * The document is untrusted, so nothing it sends is used before it is checked
 * here, and only four methods exist. What a call may actually do is decided by
 * the server; these checks keep malformed messages away from it and stop a page
 * from flooding it. Nothing about the session, no token and no address, is ever
 * sent the other way.
 */
const METHODS = ['list', 'get', 'create', 'update']
const TABLE_KEY = /^[A-Za-z][A-Za-z0-9_-]{0,39}$/
const REQUEST_ID = /^[A-Za-z0-9_-]{8,64}$/
const VERSION = /^[a-f0-9]{1,64}$/

export const MAX_ACTIVE_CALLS = 6
export const MAX_WAITING_CALLS = 60
export const MAX_CALL_SIZE = 256 * 1024

const isPlainObject = (value) =>
  !!value && typeof value === 'object' && !Array.isArray(value)
const isRowId = (value) => Number.isSafeInteger(value) && value > 0

/** What `list` may ask for; anything else the page adds is dropped. */
function checkListParams(params) {
  const { search, filters, sort, page, size } = params
  if (search !== undefined && search !== null && typeof search !== 'string') {
    return null
  }
  if ([filters, sort].some((item) => item && !Array.isArray(item))) {
    return null
  }
  return { search, filters, sort, page, size }
}

/**
 * @returns The call with only the parts that are known, or null when the message
 *   is not one a page's runtime sends.
 */
export function checkCall(message) {
  if (
    !METHODS.includes(message.method) ||
    typeof message.table !== 'string' ||
    !TABLE_KEY.test(message.table) ||
    !isPlainObject(message.params)
  ) {
    return null
  }

  let params
  try {
    const text = JSON.stringify(message.params)
    if (text.length > MAX_CALL_SIZE) {
      return null
    }
    params = JSON.parse(text)
  } catch {
    return null
  }

  const call = { method: message.method, table: message.table }
  if (call.method === 'list') {
    const query = checkListParams(params)
    return query && { ...call, query }
  }
  if (call.method !== 'create') {
    // A row id often comes out of the address or a form as text.
    const rowId =
      typeof params.rowId === 'string' && /^\d+$/.test(params.rowId)
        ? Number(params.rowId)
        : params.rowId
    if (!isRowId(rowId)) {
      return null
    }
    call.rowId = rowId
  }
  if (call.method === 'get') {
    return call
  }
  if (
    !isPlainObject(params.values) ||
    typeof params.requestId !== 'string' ||
    !REQUEST_ID.test(params.requestId)
  ) {
    return null
  }
  call.values = params.values
  call.requestId = params.requestId
  if (call.method === 'update') {
    if (typeof params.version !== 'string' || !VERSION.test(params.version)) {
      return null
    }
    call.version = params.version
  }
  return call
}

/**
 * @param {MessagePort} port The document's own port. It dies with the document.
 * @param {Function} runCall Runs a checked call; resolves to the value.
 * @param {Function} describeError Turns what `runCall` throws, or a code such as
 *   'invalid', into the `{ code, message, … }` the page gets.
 * @param {Function} onGo Called with the screen and params the page asks for.
 * @param {Function} onHeight Called with the height the page reports.
 * @param {Function} onAlive Called when the document answers a `jadawel:ping`.
 * @param {Function} onGone Called when the document is gone. Not every browser says
 *   so, which is what the ping is for.
 */
export function createPageBridge({
  port,
  runCall,
  describeError,
  onGo,
  onHeight,
  onAlive,
  onGone,
}) {
  const waiting = []
  let active = 0
  let open = true

  const send = (message) => {
    if (open) {
      // Serialised to plain data first. What is sent is assembled from store
      // state, so its objects are Vue reactive Proxies, and posting runs the
      // structured clone algorithm, which throws DataCloneError on a Proxy. The
      // page would then simply never receive anything. It is all JSON from the
      // API to begin with, so a round trip costs nothing and loses nothing.
      port.postMessage(JSON.parse(JSON.stringify(message)))
    }
  }

  const refuse = (id, code) =>
    send({
      type: 'jadawel:result',
      id,
      ok: false,
      error: describeError(code),
    })

  const runNext = async () => {
    if (!open || active >= MAX_ACTIVE_CALLS || waiting.length === 0) {
      return
    }
    const { id, call } = waiting.shift()
    active += 1
    try {
      const value = await runCall(call)
      send({ type: 'jadawel:result', id, ok: true, value })
    } catch (error) {
      send({
        type: 'jadawel:result',
        id,
        ok: false,
        error: describeError(error),
      })
    } finally {
      active -= 1
      runNext()
    }
  }

  port.onmessage = ({ data: message }) => {
    if (!open || !isPlainObject(message)) {
      return
    }
    if (message.type === 'jadawel:height') {
      onHeight(message.height)
    } else if (message.type === 'jadawel:pong') {
      onAlive()
    } else if (message.type === 'jadawel:go') {
      onGo(message.screen, message.params)
    } else if (message.type === 'jadawel:call') {
      if (!isRowId(message.id)) {
        return
      }
      const call = checkCall(message)
      if (!call) {
        refuse(message.id, 'invalid')
      } else if (waiting.length >= MAX_WAITING_CALLS) {
        refuse(message.id, 'rate_limited')
      } else {
        waiting.push({ id: message.id, call })
        runNext()
      }
    }
  }

  port.onclose = () => {
    if (open) {
      onGone()
    }
  }

  return {
    send,
    close() {
      open = false
      waiting.length = 0
      port.onmessage = null
      port.onclose = null
      port.close()
    },
  }
}
