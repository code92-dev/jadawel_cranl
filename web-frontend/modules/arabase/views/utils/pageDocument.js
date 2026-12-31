/**
 * Assembles the document that goes into the page view's iframe.
 *
 * Kept pure and separate from the component because this is where the security
 * boundary is actually drawn, and a pure function is something tests can pin
 * down: given any author HTML — a full document, a bare fragment, something
 * malformed — the policy has to end up first in <head>.
 *
 * The iframe itself is rendered with sandbox="allow-scripts" and deliberately
 * without allow-same-origin, so the document has an opaque origin: no cookies,
 * no localStorage, no reach into the parent. CSP restricts resource requests,
 * but does not prevent the frame navigating itself. Authors must still be
 * trusted with the rows supplied to their scripts.
 */

const DOCTYPE = /^\s*<!doctype\b[^>]*>/i

/**
 * The runtime the author writes against. Documented for them in
 * `backend/src/arabase/mcp/page/contract.py`, which is what the AI reads before
 * it writes a page — the two must stay in step.
 *
 * It opens a private MessageChannel to the embedding page as the very first
 * thing, before any author code. Everything else, rows included, goes through
 * that port. A port dies with its document, so if the frame ever moves to
 * another address, whatever loads there cannot speak for this page.
 */
export const BOOTSTRAP_SCRIPT = `
(function () {
  var dataCallbacks = []
  var routeCallbacks = []
  var changeCallbacks = Object.create(null)
  var data = null
  // No prototype, so a table key such as 'constructor' is just a key.
  var tables = Object.create(null)
  var handles = Object.create(null)
  var pending = {}
  var nextCall = 1
  var stateArrived = false
  var resolveReady
  var stateKnown = new Promise(function (resolve) {
    resolveReady = resolve
  })

  function run(cb, value) {
    try {
      cb(value)
    } catch (e) {
      // A throwing page callback must not take the rest of the runtime with it.
      if (window.console && console.error) console.error(e)
    }
  }

  function subscribe(list, cb) {
    list.push(cb)
    return function () {
      var index = list.indexOf(cb)
      if (index !== -1) list.splice(index, 1)
    }
  }

  function post(message) {
    if (send) send(message)
  }

  // ----- Calls -------------------------------------------------------------

  function failure(error, tableKey) {
    var result = new Error((error && error.message) || 'The call failed.')
    result.code = (error && error.code) || 'failed'
    if (error && error.fields) result.fields = error.fields
    if (error && error.current && tables[tableKey]) {
      result.current = toRow(tableKey, error.current)
    }
    return result
  }

  function call(method, tableKey, params) {
    return new Promise(function (resolve, reject) {
      var id = nextCall++
      var message = {
        type: 'jadawel:call',
        id: id,
        method: method,
        table: tableKey,
        params: params,
      }
      pending[id] = { resolve: resolve, reject: reject, table: tableKey }
      try {
        // Values the page made itself: dropping what is not plain data here
        // turns a DataCloneError into an ordinary answer.
        post(JSON.parse(JSON.stringify(message)))
      } catch (e) {
        delete pending[id]
        reject(failure({ code: 'invalid', message: String(e) }))
      }
    })
  }

  function requestId() {
    var bytes = new Uint8Array(16)
    window.crypto.getRandomValues(bytes)
    var text = ''
    for (var i = 0; i < bytes.length; i++) {
      text += (bytes[i] + 256).toString(16).slice(1)
    }
    return text
  }

  function toRow(tableKey, row) {
    // Never a row that only looks empty: a page could save those blanks.
    if (!tables[tableKey]) throw failure(null, tableKey)
    var values = {}
    var raw = row.raw || {}
    var fields = tables[tableKey].fields
    for (var i = 0; i < fields.length; i++) {
      var key = 'field_' + fields[i].id
      if (key in raw) values[fields[i].name] = raw[key]
    }
    return {
      id: row.id,
      order: row.order,
      version: row.version,
      values: values,
      raw: raw,
    }
  }

  function table(key) {
    key = String(key)
    if (handles[key]) return handles[key]

    var none = { read: false, add: false, edit: false }
    var handle = {
      key: key,
      list: function (query) {
        return call('list', key, query || {}).then(function (page) {
          return {
            rows: page.rows.map(function (row) {
              return toRow(key, row)
            }),
            count: page.count,
            page: page.page,
            size: page.size,
          }
        })
      },
      get: function (rowId) {
        return call('get', key, { rowId: rowId }).then(function (row) {
          return toRow(key, row)
        })
      },
      create: function (values, options) {
        return call('create', key, {
          values: values || {},
          requestId: (options && options.requestId) || requestId(),
        }).then(function (row) {
          return toRow(key, row)
        })
      },
      update: function (row, values, options) {
        return call('update', key, {
          rowId: row && row.id,
          version: row && row.version,
          values: values || {},
          requestId: (options && options.requestId) || requestId(),
        }).then(function (updated) {
          return toRow(key, updated)
        })
      },
      onChange: function (cb) {
        if (typeof cb !== 'function') return function () {}
        if (!changeCallbacks[key]) changeCallbacks[key] = []
        return subscribe(changeCallbacks[key], cb)
      },
    }
    // Read when used, so a handle taken once keeps telling the truth after the
    // app's rights change.
    Object.defineProperty(handle, 'name', {
      enumerable: true,
      get: function () {
        return tables[key] ? tables[key].name : key
      },
    })
    Object.defineProperty(handle, 'fields', {
      enumerable: true,
      get: function () {
        return tables[key] ? tables[key].fields : []
      },
    })
    Object.defineProperty(handle, 'can', {
      enumerable: true,
      get: function () {
        return tables[key] ? tables[key].can : none
      },
    })
    handles[key] = handle
    return handle
  }

  // ----- The page's own screens --------------------------------------------

  function go(screen, params) {
    var screens = (api.app && api.app.screens) || []
    var known = screens.some(function (item) {
      return item.key === screen
    })
    if (!known) {
      if (window.console && console.warn) {
        console.warn('jadawel.go: unknown screen', screen)
      }
      return
    }
    try {
      post(
        JSON.parse(
          JSON.stringify({
            type: 'jadawel:go',
            screen: screen,
            params: params || {},
          })
        )
      )
    } catch (e) {
      if (window.console && console.warn) console.warn('jadawel.go:', e)
    }
  }

  var api = {
    fields: [],
    rows: [],
    view: null,
    app: null,
    route: { screen: null, params: {} },
    ready: stateKnown,
    table: table,
    go: go,
    onRoute: function (cb) {
      if (typeof cb !== 'function') return function () {}
      if (stateArrived) run(cb, api.route)
      return subscribe(routeCallbacks, cb)
    },
    onData: function (cb) {
      if (typeof cb !== 'function') return
      dataCallbacks.push(cb)
      if (data) run(cb, data)
    },
    setHeight: function (px) {
      post({ type: 'jadawel:height', height: Math.ceil(px) })
    },
  }

  // ----- Messages from the embedding page ----------------------------------

  function setDirection(dir, locale) {
    if (!dir) return
    document.documentElement.setAttribute('dir', dir)
    if (locale) document.documentElement.setAttribute('lang', locale)
  }

  function fire(list, value) {
    // A copy: a callback may unsubscribe itself while the list is walked.
    var copy = list.slice()
    for (var i = 0; i < copy.length; i++) run(copy[i], value)
  }

  function announceChange(change) {
    Object.keys(changeCallbacks).forEach(function (key) {
      fire(changeCallbacks[key], change)
    })
  }

  var receive = {
    // Only a document that is still there can answer, which is the point.
    'jadawel:ping': function () {
      post({ type: 'jadawel:pong' })
    },
    'jadawel:data': function (message) {
      data = message.payload
      api.fields = data.fields
      api.rows = data.rows
      api.view = data.view
      if (data.view) setDirection(data.view.dir, data.view.locale)
      fire(dataCallbacks, data)
      // Re-measure after the page has drawn its data. The observer below only
      // speaks up when the height *changes*, so if the parent missed the first
      // measurement it would otherwise never hear another one.
      setTimeout(reportHeight, 0)
    },
    'jadawel:state': function (message) {
      var first = !stateArrived
      api.app = message.payload.app
      tables = Object.assign(Object.create(null), message.payload.tables)
      api.route = message.payload.route
      stateArrived = true
      setDirection(api.app.dir, api.app.locale)
      if (first) {
        resolveReady()
        fire(routeCallbacks, api.route)
      } else {
        // Rights or fields changed while the page is open.
        announceChange({ table: null, reason: 'app' })
      }
    },
    'jadawel:route': function (message) {
      api.route = message.payload
      fire(routeCallbacks, api.route)
    },
    'jadawel:change': function (message) {
      announceChange(message.payload)
    },
    'jadawel:result': function (message) {
      var waiting = pending[message.id]
      if (!waiting) return
      delete pending[message.id]
      // The server can be faster than the state, which has the names of the fields.
      stateKnown.then(function () {
        if (message.ok) waiting.resolve(message.value)
        else waiting.reject(failure(message.error, waiting.table))
      })
    },
  }

  // Bound now: the page's code can replace MessagePort's methods later, and would
  // otherwise be handed the port with the next message.
  var send = null
  if (window.parent && window.parent !== window) {
    var channel = new MessageChannel()
    var port = channel.port1
    send = port.postMessage.bind(port)
    port.onmessage = function (event) {
      var message = event.data
      if (!message || typeof message.type !== 'string') return
      if (Object.prototype.hasOwnProperty.call(receive, message.type)) {
        receive[message.type](message)
      }
    }
    // '*' because the parent's origin is not known here. The message holds
    // nothing but the port, and only the first one a document sends counts.
    window.parent.postMessage({ type: 'jadawel:ready' }, '*', [channel.port2])
  }

  // ----- Height ------------------------------------------------------------

  var lastHeight = 0
  function reportHeight() {
    // Measured on <body>, never on <html>. The root element is stretched to the
    // frame's own height, so measuring it hands the parent back the size it
    // just set — the frame then keeps whatever height it first had, with the
    // page's real content sitting in the top of it and blank space below.
    // <body> is content-sized, so it says what the document actually needs.
    if (!document.body) return
    var height = document.body.scrollHeight
    // A pixel or two of drift is rounding, not a change worth a round trip.
    if (height && Math.abs(height - lastHeight) > 2) {
      lastHeight = height
      post({ type: 'jadawel:height', height: height })
    }
  }

  // This script runs inside <head>, so there is no body to watch yet.
  function startObserving() {
    if (window.ResizeObserver && document.body) {
      new ResizeObserver(reportHeight).observe(document.body)
    }
    reportHeight()
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startObserving)
  } else {
    startObserving()
  }
  window.addEventListener('load', reportHeight)

  window.jadawel = api
})()
`

const BASE_STYLE = `
  html, body { margin: 0; padding: 0; }
  body { font-family: system-ui, "Segoe UI", Tahoma, sans-serif; }
`

/**
 * Build the <head> content Jadawel always injects, policy first.
 *
 * A page can add its own CSP meta and cannot loosen ours by doing so: multiple
 * policies combine restrictively, every one of them has to allow a request.
 */
function injectedHead(contentSecurityPolicy, kitScript) {
  const meta = `<meta http-equiv="Content-Security-Policy" content="${escapeAttribute(
    contentSecurityPolicy
  )}">`
  // Charset sits directly behind the policy so it stays inside the first 1024
  // bytes the parser looks at, rather than behind the bootstrap script.
  const charset = '<meta charset="utf-8">'
  const kit = kitScript
    ? `<script>${kitScript.replace(/<\/(script)/gi, '<\\/$1')}</script>`
    : ''
  return `${meta}${charset}<style>${BASE_STYLE}</style><script>${BOOTSTRAP_SCRIPT}</script>${kit}`
}

function escapeAttribute(value) {
  return String(value).replace(/&/g, '&amp;').replace(/"/g, '&quot;')
}

/**
 * @param {string} html The document or fragment the author wrote.
 * @param {string} contentSecurityPolicy The policy, computed by the backend.
 * @param {string} kitScript The interface kit, for a page that asked for it.
 *   Our own code, so it does not count towards the page's size limit.
 * @param {boolean} inLabib Whether Labib's own window shows it. The frame can't tell
 *   by the browser's name, which Labib's window adds to for the outer page only.
 * @returns {string} A complete document suitable for an iframe's srcdoc.
 */
export function buildPageDocument(
  html,
  contentSecurityPolicy,
  kitScript = '',
  inLabib = false
) {
  if (
    typeof contentSecurityPolicy !== 'string' ||
    !contentSecurityPolicy.trim()
  ) {
    // Never render author code if the API did not supply its security policy.
    return '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;"></head><body></body></html>'
  }
  const source = typeof html === 'string' ? html : ''
  const doctypeMatch = source.match(DOCTYPE)
  const body = doctypeMatch ? source.slice(doctypeMatch[0].length) : source

  // Parse the trusted head before *any* author markup. Looking for a head tag
  // in the source can match comments, script strings or quoted attributes and
  // leave the policy inert. The HTML parser handles the author's full document
  // or fragment after this prefix, including merging html/body attributes.
  // Leave the head open so authored titles, styles and metadata still belong
  // to it until the parser encounters the author's body content.
  return `<!doctype html><html${inLabib ? ' data-in-labib' : ''}><head>${injectedHead(contentSecurityPolicy, kitScript)}${body}</html>`
}
