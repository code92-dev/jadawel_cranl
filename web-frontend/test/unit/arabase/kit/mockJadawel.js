/**
 * A stand-in for `window.jadawel` as the page runtime provides it, for testing
 * the kit and the pages built with it. It follows the agreed contract (rows,
 * error codes, versions, request ids, server paging) and keeps rows in memory.
 *
 * One self-contained function on purpose: the browser check of the first app
 * turns it into text and runs it inside a page.
 */
export function createMockJadawel({
  app = {},
  tables = [],
  route = { screen: '', params: {} },
  delay = 0,
  maxSize = 200,
} = {}) {
  // Without an approval for exactly this document nothing is open.
  const UNAPPROVED = ['not_approved', 'changed', 'stale']
  const copy = (value) => JSON.parse(JSON.stringify(value))
  const store = {}
  const listeners = { data: [], route: [] }
  const history = []
  const done = new Map()
  const calls = []
  let failures = []
  let nextId = 1000
  let versions = 0
  /** An opaque text that changes with every save. */
  const version = () => (++versions).toString(16).padStart(8, 'a')

  // The runtime's messages are sentences for the person; these say they came
  // from it.
  const fail = (code, extra = {}) =>
    Object.assign(new Error(`Message for ${code}.`), { code, ...extra })
  const wait = () => new Promise((resolve) => setTimeout(resolve, delay))
  const maybeFail = (action) => {
    const index = failures.findIndex((item) => item.action === action)
    if (index < 0) return null
    return failures.splice(index, 1)[0]
  }

  tables.forEach((table) => {
    store[table.key] = {
      ...table,
      rights: table.rights || ['read', 'add', 'edit'],
      rows: copy(table.rows || []).map((row, index) => ({
        id: row.id || index + 1,
        order: String(index + 1),
        version: version(),
        cells: row.values,
      })),
    }
  })
  const changeListeners = []
  const announce = (change) =>
    [...changeListeners].forEach((callback) => callback(change))

  const fieldOf = (table, ref) => {
    const field = table.fields.find(
      (item) =>
        item.name === ref || item.id === ref || `field_${item.id}` === ref
    )
    if (!field) throw fail('invalid', { message: `No field ${ref}` })
    return field
  }
  const primary = (table) => table.fields[0]
  const nameOf = (key, id) => {
    const table = store[key]
    const row = table && table.rows.find((item) => item.id === id)
    return row ? String(row.cells[primary(table).name] ?? '') : ''
  }
  const optionOf = (field, value) => {
    const wanted = value && typeof value === 'object' ? value.id : value
    return (field.options || []).find(
      (option) =>
        String(option.id) === String(wanted) || option.value === wanted
    )
  }

  /** A stored cell in the shape the page receives. */
  const read = (field, value) => {
    if (field.type === 'single_select') return optionOf(field, value) || null
    if (field.type === 'multiple_select') {
      return (value || []).map((item) => optionOf(field, item)).filter(Boolean)
    }
    if (field.type === 'link_row') {
      return (value || []).map((id) => ({
        id,
        value: nameOf(field.linkTable, id),
      }))
    }
    if (field.type === 'number' && value !== null && value !== undefined) {
      return field.decimals
        ? Number(value).toFixed(field.decimals)
        : String(value)
    }
    return value ?? null
  }
  const shape = (table, row) => {
    const values = {}
    const raw = {}
    table.fields.forEach((field) => {
      const value = read(field, row.cells[field.name])
      values[field.name] = value
      raw[`field_${field.id}`] = value
    })
    return copy({
      id: row.id,
      order: row.order,
      version: row.version,
      values,
      raw,
    })
  }

  const text = (value) =>
    Array.isArray(value)
      ? value.map(text).join(' ')
      : value && typeof value === 'object'
        ? String(value.value)
        : String(value ?? '')
  const compare = (field, a, b) => {
    if (a === null || b === null) return (a === null) - (b === null)
    return field.type === 'number'
      ? Number(a) - Number(b)
      : text(a).localeCompare(text(b), 'ar')
  }
  const matches = (table, row, { field: ref, op, value }) => {
    const field = fieldOf(table, ref)
    const cell = read(field, row.cells[field.name])
    const empty = cell === null || cell === '' || cell.length === 0
    const order = () =>
      field.type === 'number'
        ? Number(cell) - Number(value)
        : String(cell).slice(0, 10).localeCompare(String(value))
    const same = () =>
      field.type === 'single_select'
        ? Boolean(cell) && optionOf(field, value)?.id === cell.id
        : String(cell) === String(value)
    const tests = {
      equal: same,
      not_equal: () => !same(),
      contains: () =>
        text(cell).toLowerCase().includes(text(value).toLowerCase()),
      higher_than: () => !empty && order() > 0,
      lower_than: () => !empty && order() < 0,
      empty: () => empty,
      not_empty: () => !empty,
      link_row_has: () =>
        (cell || []).some((item) => item.id === Number(value)),
    }
    if (!tests[op]) throw fail('invalid', { message: `No operator ${op}` })
    return tests[op]()
  }

  const check = (table, values) => {
    const errors = {}
    const cells = {}
    Object.entries(values).forEach(([ref, value]) => {
      const field = fieldOf(table, ref)
      const bad = (message) => (errors[`field_${field.id}`] = [message])
      if (field.readOnly) bad('read only')
      else if (value === null) cells[field.name] = null
      else if (field.type === 'number') {
        if (isNaN(Number(value))) bad('not a number')
        else cells[field.name] = String(value)
      } else if (field.type === 'single_select') {
        const option = optionOf(field, value)
        if (option) cells[field.name] = option.id
        else bad('unknown option')
      } else if (field.type === 'link_row') {
        const known = value.every((id) =>
          store[field.linkTable].rows.some((row) => row.id === id)
        )
        if (known) cells[field.name] = value
        else bad('unknown row')
      } else cells[field.name] = value
    })
    if (Object.keys(errors).length) {
      throw fail('invalid', { message: 'invalid', fields: errors })
    }
    return cells
  }

  const can = (table, right) =>
    table.rights.includes(right) &&
    (right === 'read' || api.app.canSave !== false)

  const write = async (key, action, right, args, run) => {
    const table = store[key]
    calls.push({ key, action, ...copy(args) })
    await wait()
    const failure = maybeFail(action)
    if (failure && !failure.afterSaving) throw fail(failure.code, failure.extra)
    if (!can(table, right)) {
      throw fail(
        UNAPPROVED.includes(api.app.reason) ? 'not_approved' : 'not_allowed'
      )
    }
    const { requestId } = args
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(requestId)) throw fail('invalid')
    if (!done.has(requestId)) {
      const row = run(table)
      done.set(requestId, shape(table, row))
      announce({ table: key, reason: 'save' })
    }
    if (failure) throw fail(failure.code, failure.extra)
    return copy(done.get(requestId))
  }

  // As in the runtime: an unknown or closed table is still a handle, without
  // fields or rights, whose calls are refused.
  const isOpen = (key) =>
    Boolean(store[key]) &&
    ![...UNAPPROVED, 'public', 'off', 'offline'].includes(api.app.reason)
  const handles = {}
  const handle = (key) => (handles[key] = handles[key] || makeHandle(key))
  const makeHandle = (key) => {
    const table = store[key] || { fields: [], rights: [], rows: [] }
    const guard = () => {
      if (!isOpen(key)) {
        throw fail(
          UNAPPROVED.includes(api.app.reason) ? 'not_approved' : 'not_allowed'
        )
      }
    }
    let request = 0
    const newId = () => `${key}-${Date.now()}-${++request}`
    return {
      key,
      get name() {
        return isOpen(key) ? table.name || key : key
      },
      get fields() {
        if (!isOpen(key)) return []
        return copy(
          table.fields.map((field, index) => ({
            order: index,
            primary: index === 0,
            readOnly: false,
            ...field,
          }))
        )
      },
      get can() {
        const open = isOpen(key)
        return {
          read: open && can(table, 'read'),
          add: open && can(table, 'add'),
          edit: open && can(table, 'edit'),
        }
      },
      async list({
        search,
        filters = [],
        sort = [],
        page = 1,
        size = 50,
      } = {}) {
        calls.push({
          key,
          action: 'list',
          ...copy({ search, filters, sort, page, size }),
        })
        await wait()
        guard()
        const failure = maybeFail('list')
        if (failure) throw fail(failure.code, failure.extra)
        if (sort.length > 3 || filters.length > 20) throw fail('invalid')
        const used = Math.min(size, maxSize)
        const wanted = String(search || '').toLowerCase()
        const found = table.rows
          .filter(
            (row) =>
              !wanted ||
              table.fields.some((field) =>
                text(read(field, row.cells[field.name]))
                  .toLowerCase()
                  .includes(wanted)
              )
          )
          .filter((row) =>
            filters.every((filter) => matches(table, row, filter))
          )
          .sort((a, b) => {
            for (const { field: ref, dir } of sort) {
              const field = fieldOf(table, ref)
              const result = compare(
                field,
                read(field, a.cells[field.name]),
                read(field, b.cells[field.name])
              )
              if (result) return dir === 'desc' ? -result : result
            }
            return Number(a.order) - Number(b.order)
          })
        return {
          rows: found
            .slice((page - 1) * used, page * used)
            .map((row) => shape(table, row)),
          count: found.length,
          page,
          size: used,
        }
      },
      async get(id) {
        calls.push({ key, action: 'get', id })
        await wait()
        guard()
        const failure = maybeFail('get')
        if (failure) throw fail(failure.code, failure.extra)
        const row = table.rows.find((item) => item.id === id)
        if (!row) throw fail('failed', { message: 'No such row' })
        return shape(table, row)
      },
      create(values, { requestId = newId() } = {}) {
        return write(key, 'create', 'add', { values, requestId }, () => {
          const cells = check(table, values)
          const row = {
            id: nextId++,
            order: String(table.rows.length + 1),
            version: version(),
            cells,
          }
          table.rows.push(row)
          return row
        })
      },
      update(target, values, { requestId = newId() } = {}) {
        const args = {
          id: target.id,
          version: target.version,
          values,
          requestId,
        }
        return write(key, 'update', 'edit', args, () => {
          const row = table.rows.find((item) => item.id === target.id)
          if (!row) throw fail('failed', { message: 'No such row' })
          if (row.version !== target.version) {
            throw fail('conflict', { current: shape(table, row) })
          }
          Object.assign(row.cells, check(table, values))
          row.version = version()
          return row
        })
      },
      onChange(callback) {
        changeListeners.push(callback)
        return () =>
          changeListeners.splice(changeListeners.indexOf(callback), 1)
      },
    }
  }

  const setRoute = (next) => {
    api.route = next
    listeners.route.forEach((callback) => callback(next))
  }
  const api = {
    ready: wait(),
    app: {
      id: 1,
      name: 'App',
      locale: 'en',
      dir: 'ltr',
      user: { name: 'Sara' },
      canSave: true,
      reason: null,
      reasonText: null,
      screens: [],
      fullScreen: false,
      ...app,
    },
    table: handle,
    route,
    go(screen, params = {}) {
      if (!api.app.screens.some((item) => item.key === screen)) return
      history.push(api.route)
      // An address carries text; whole numbers are given back as numbers.
      const kept = Object.entries(params)
        .filter(([, value]) => String(value ?? '') !== '')
        .map(([name, value]) => [
          name,
          /^-?\d+$/.test(value) ? Number(value) : String(value),
        ])
      setRoute({ screen, params: Object.fromEntries(kept) })
    },
    onRoute(callback) {
      api.ready.then(() => callback(api.route))
      listeners.route.push(callback)
    },
    onData(callback) {
      listeners.data.push(callback)
    },
    /** What only a test may do. */
    mock: {
      calls,
      rows: (key) => store[key].rows,
      back: () => setRoute(history.pop()),
      /** The next call of `action` fails; `afterSaving` loses only the answer. */
      failNext: (action, code, extra = {}) =>
        failures.push({ action, code, afterSaving: extra.afterSaving, extra }),
      reset: () => (failures = []),
      /** Another person saves a row; this window is not told. */
      editElsewhere(key, id, values) {
        const row = store[key].rows.find((item) => item.id === id)
        Object.assign(row.cells, values)
        row.version = version()
      },
      refresh() {
        announce({ table: null, reason: 'refresh' })
      },
      setApp(next) {
        api.app = { ...api.app, ...next }
        announce({ table: null, reason: 'app' })
      },
    },
  }
  return api
}
