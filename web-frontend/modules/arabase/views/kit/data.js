/* global kit */
// Hooks that read rows and the current screen.

const { jadawel, hooks } = kit
const { useState, useEffect, useRef, useCallback } = hooks

// The most the runtime gives at once, and where totals over all rows stop.
const PAGE_SIZE = 200
const MAX_ROWS = 1000

/**
 * A query as the runtime expects it: fields by name, a choice by its id even
 * when the author wrote its text, a linked row by a number.
 */
const prepare = (table, query) => {
  const named = (item) => {
    const field = kit.fieldOf(table, item.field)
    if (!field) throw kit.problem('unknownField', { name: item.field })
    return { ...item, field: field.name }
  }
  const filters = (query.filters || []).map((filter) => {
    const item = named(filter)
    const { type, options } = kit.fieldOf(table, item.field)
    let { value } = item
    if (type === 'single_select') {
      const option = (options || []).find((one) => one.value === value)
      if (option) value = option.id
    } else if (item.op === 'link_row_has') {
      value = Number(value)
    }
    return { ...item, value }
  })
  // A field this person may not see cannot sort, but a filter on one must not
  // be dropped: the rows would look narrowed and not be.
  const sort = (query.sort || [])
    .filter((item) => kit.fieldOf(table, item.field))
    .map(named)
  return { ...query, filters, sort }
}

async function readAll(table, query, max, isCurrent) {
  const rows = new Map()
  let count = 0
  for (let page = 1; rows.size < max; page++) {
    const part = await table.list({ ...query, page, size: PAGE_SIZE })
    count = part.count
    part.rows.forEach((row) => rows.set(row.id, row))
    const size = part.size || PAGE_SIZE
    if (!part.rows.length || page * size >= count || !isCurrent()) break
  }
  const list = [...rows.values()].slice(0, max)
  return { rows: list, count, complete: list.length >= count }
}

/** Shared by the row hooks: load, keep the old result while loading again. */
function useLoad(load, key) {
  const [state, setState] = useState({ loading: true, error: null })
  const turn = useRef(0)
  const latest = useRef(load)
  latest.current = load
  const reload = useCallback(async () => {
    const mine = ++turn.current
    const isCurrent = () => mine === turn.current
    setState((old) => ({ ...old, loading: true }))
    try {
      const result = await latest.current(isCurrent)
      if (isCurrent()) setState({ ...result, loading: false, error: null })
    } catch (error) {
      if (isCurrent()) setState((old) => ({ ...old, loading: false, error }))
    }
  }, [])
  useEffect(() => {
    reload()
    // Whatever is still on its way belongs to an older question.
    return () => {
      turn.current++
    }
  }, [key])
  useEffect(() => kit.on('change', reload), [])
  return { ...state, reload }
}

/**
 * Rows of a table: `{ rows, count, complete, loading, error, reload }`.
 * `{ all: true }` reads page after page up to `max` rows (1000), for totals and
 * charts; `complete` is false when the table has more.
 */
const useRows = (table, query = {}) => {
  const { all, max = MAX_ROWS, ...rest } = query
  const state = useLoad(
    async (isCurrent) => {
      kit.requireTable(table)
      const ask = prepare(table, rest)
      if (all) return readAll(table, ask, max, isCurrent)
      const result = await table.list(ask)
      return { ...result, complete: result.rows.length >= result.count }
    },
    kit.tableId(table) + JSON.stringify(query)
  )
  return { rows: [], count: 0, complete: true, ...state }
}

/** One row by its id: `{ row, loading, error, reload }`. */
const useRow = (table, id) => {
  const state = useLoad(
    async () => {
      kit.requireTable(table)
      return { id, row: await table.get(Number(id)) }
    },
    `${kit.tableId(table)}:${id}`
  )
  // Never show the previous record under the address of the next one.
  return state.id === id ? state : { ...state, row: null }
}

let route = null
const readRoute = () => {
  const { screen = '', params = {} } = jadawel.route || {}
  route = { screen: screen || '', params: params || {} }
  kit.emit('route')
}
/** The current screen and its parameters: `{ screen, params }`. */
const useRoute = () => {
  if (!route) {
    readRoute()
    if (jadawel.onRoute) jadawel.onRoute(readRoute)
  }
  kit.useSignal('route')
  return route
}
const go = (screen, params) => jadawel.go(screen, params || {})

/** A table by its key. Without access to it, the screen says so by itself. */
const useTable = (key) => {
  kit.useApp()
  const table = kit.tableByKey(key)
  if (!table) throw kit.missingTable()
  return table
}

/**
 * Total of a field over rows, rounded once so 0.1 + 0.2 stays 0.3. Null when the
 * person may not see the field: a zero would be a wrong answer.
 */
const sum = (rows, name) => {
  if (rows.length && !(name in rows[0].values)) return null
  const total = rows.reduce(
    (before, row) => before + kit.toNumber(row.values[name]),
    0
  )
  return Math.round(total * 1e6) / 1e6
}

Object.assign(kit, { useRows, useRow, useRoute, go, useTable })
Object.assign(kit.ui, { useRows, useRow, useRoute, useTable, go, sum })
