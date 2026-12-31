/* global kit */
// Language, formatting, field helpers and errors. No components here.

const { jadawel, preact, hooks } = kit
const { useState, useEffect } = hooks

const app = () => jadawel.app || {}
const isArabic = () =>
  String(app().locale || document.documentElement.lang || 'ar').startsWith('ar')

/** One of the kit's own texts, in the person's language. */
kit.say = (key, params) => {
  const text = kit.texts[isArabic() ? 'ar' : 'en'][key] || key
  return params
    ? text.replace(/\{(\w+)\}/g, (all, name) => params[name] ?? all)
    : text
}
/** For page authors: `tr('العملاء', 'Customers')`. */
const tr = (arabic, english) => (isArabic() ? arabic : (english ?? arabic))

// ---- numbers and dates: Western digits in both languages -------------------

const toNumber = (value) => {
  const number = typeof value === 'number' ? value : parseFloat(value)
  return Number.isFinite(number) ? number : 0
}
// A left-to-right mark keeps the minus sign in front of the number in Arabic.
const signed = (number, text) => (number < 0 ? '\u200e-' : '') + text
const formatNumber = (value, decimals) => {
  if (value === null || value === undefined || value === '') return ''
  const number = toNumber(value)
  return signed(
    number,
    Math.abs(number).toLocaleString('en-US', {
      minimumFractionDigits: decimals ?? 0,
      maximumFractionDigits: decimals ?? 2,
    })
  )
}
const formatCompact = (value) => {
  const number = toNumber(value)
  const size = Math.abs(number)
  const [divisor, unit] =
    size >= 1e9
      ? [1e9, 'billion']
      : size >= 1e6
        ? [1e6, 'million']
        : size >= 1e4
          ? [1e3, 'thousand']
          : [1, '']
  const short = signed(
    number,
    (size / divisor).toLocaleString('en-US', { maximumFractionDigits: 1 })
  )
  if (!unit) return short
  return isArabic() ? `${short} ${kit.say(unit)}` : short + kit.say(unit)
}
/** Two decimals, or `decimals` of them: 0 suits a large figure. */
const formatMoney = (value, currency, decimals = 2) => {
  if (value === null || value === undefined || value === '') return ''
  const amount = formatNumber(value, decimals)
  const name = currency || tr('ر.س', 'SAR')
  return isArabic() ? `${amount} ${name}` : `${name} ${amount}`
}
const pad = (number) => String(number).padStart(2, '0')
/** The local parts of an ISO date. A date without a time is never shifted. */
const dateParts = (value) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})(T.*)?$/.exec(String(value || ''))
  if (!match) return null
  if (!match[4]) return { y: match[1], m: match[2], d: match[3] }
  const date = new Date(value)
  if (isNaN(date)) return null
  return {
    y: String(date.getFullYear()),
    m: pad(date.getMonth() + 1),
    d: pad(date.getDate()),
    time: `${pad(date.getHours())}:${pad(date.getMinutes())}`,
  }
}
const formatDate = (value) => {
  const parts = dateParts(value)
  if (!parts) return ''
  const { y, m, d, time } = parts
  return `${d}/${m}/${y}${time ? ` ${time}` : ''}`
}
/** `2026-03` or any ISO date to `مارس 2026`; `short` leaves the year out. */
const formatMonth = (value, short) => {
  const [year, month] = String(value || '').split('-')
  const name = kit.say('months').split(' ')[Number(month) - 1]
  return name ? (short ? name : `${name} ${year}`) : ''
}
/** A date as people say it: `14 يناير`, and with `weekday` `الخميس 14 يناير`. */
const formatDay = (value, weekday) => {
  const parts = dateParts(value)
  if (!parts) return ''
  const day = `${Number(parts.d)} ${formatMonth(`${parts.y}-${parts.m}`, true)}`
  const name = kit.say('weekdays').split(' ')[
    new Date(parts.y, parts.m - 1, parts.d).getDay()
  ]
  return weekday ? `${name} ${day}` : day
}
/** Today, or `days` from today, as `YYYY-MM-DD` in the person's time zone. */
const today = (days = 0) => {
  const date = new Date()
  date.setDate(date.getDate() + days)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** Any cell value as plain text. */
const toText = (value, field) => {
  if (value === null || value === undefined || value === '') return ''
  if (Array.isArray(value)) {
    return value
      .map((item) => toText(item))
      .filter(Boolean)
      .join(tr('، ', ', '))
  }
  if (typeof value === 'object') {
    return String(value.value ?? value.visible_name ?? value.name ?? '')
  }
  if (typeof value === 'boolean') return kit.say(value ? 'yes' : 'no')
  const type = field && field.type
  if (kit.NUMBER_TYPES.includes(type) && isFinite(value)) {
    return formatNumber(value, field.decimals)
  }
  if (typeof value === 'string' && dateParts(value)) return formatDate(value)
  return String(value)
}

const fmt = {
  number: formatNumber,
  compact: formatCompact,
  money: formatMoney,
  date: formatDate,
  month: formatMonth,
  day: formatDay,
  text: toText,
}

// ---- fields and rows -------------------------------------------------------

kit.NUMBER_TYPES = ['number', 'rating', 'count', 'rollup', 'autonumber']
kit.WRITABLE_TYPES = [
  ...['text', 'long_text', 'email', 'url', 'phone_number', 'number', 'rating'],
  ...['date', 'boolean', 'single_select', 'multiple_select', 'link_row'],
]
kit.SORTABLE_TYPES = [
  ...['text', 'long_text', 'email', 'url', 'phone_number', 'number', 'rating'],
  ...['date', 'boolean', 'single_select', 'created_on', 'last_modified'],
  ...['autonumber', 'formula', 'count', 'rollup', 'duration'],
]

/** A field by its name, its id or `field_<id>`; undefined when there is none. */
kit.fieldOf = (table, ref) =>
  ref && typeof ref === 'object'
    ? ref
    : (table.fields || []).find(
        (field) =>
          field.name === ref || field.id === ref || `field_${field.id}` === ref
      )
kit.cell = (row, field) => {
  const raw = row && row.raw ? row.raw[`field_${field.id}`] : undefined
  return raw === undefined ? (row?.values?.[field.name] ?? null) : raw
}
kit.primaryOf = (table) =>
  (table.fields || []).find((field) => field.primary) || (table.fields || [])[0]
kit.rowName = (table, row) => {
  const field = kit.primaryOf(table)
  return (field && toText(kit.cell(row, field), field)) || kit.say('untitled')
}
/** Changes when the table, or the fields this person may see, change. */
kit.tableId = (table) =>
  table ? `${table.key}#${table.fields.map((f) => f.id).join()}` : ''

/**
 * One listener serves the whole kit: the runtime tells every listener about
 * every save, refresh and change of rights, whatever table it was set on.
 */
let listening = false
const listen = (table) => {
  if (listening) return
  listening = true
  table.onChange((change) => {
    if (change && change.reason === 'app') kit.emit('app')
    kit.emit('change')
  })
}
/** A table this person can use here, or null. */
kit.tableByKey = (key) => {
  if (!key) return null
  const table = jadawel.table(key)
  listen(table)
  return kit.usable(table) ? table : null
}
// The runtime hands out a handle for any key. One without fields is a table
// that is not in the app's approved settings, or not open to this person.
kit.usable = (table) => Boolean(table && table.fields && table.fields.length)
kit.requireTable = (table) => {
  if (table) listen(table)
  if (!kit.usable(table)) throw kit.missingTable()
  return table
}
kit.missingTable = () => {
  const { reason, reasonText, user } = app()
  const blocked = kit.BLOCKING.includes(reason)
  // Without an approval or a connection the runtime names nobody either.
  if (reason === 'public' || (!user && !blocked)) return kit.problem('signIn')
  const error = kit.problem('noTable')
  // The whole app is waiting for something: say what, not which table.
  if (blocked) {
    error.message = error.kitText = reasonText || kit.say('viewOnlyPending')
  }
  return error
}
kit.BLOCKING = ['public', 'off', 'not_approved', 'changed', 'stale', 'offline']

/**
 * Turn names or `{ field, … }` into `{ field, label, … }`. A field this person
 * may not see does not exist for them, so it is left out and the rest still works;
 * only when nothing is left is there something to say.
 */
kit.resolveFields = (table, entries) => {
  const missing = []
  const found = entries.flatMap((entry) => {
    // A table column may be drawn from the whole row and belong to no field.
    if (entry && !entry.field && entry.render) {
      return [{ label: '', ...entry, field: null }]
    }
    // An entry is a name, a field of the table, or a field with settings.
    const config = entry && entry.field ? entry : { field: entry }
    const field = kit.fieldOf(table, config.field)
    if (field) return [{ ...config, field, label: config.label ?? field.name }]
    missing.push(config.field)
    return []
  })
  if (missing.length) {
    if (!found.length) throw kit.problem('unknownField', { name: missing[0] })
    if (window.console) {
      console.warn(`jadawel.ui: no field ${missing.join(', ')} in ${table.key}`)
    }
  }
  return found
}

// ---- errors ----------------------------------------------------------------

const ERRORS = {
  not_allowed: 'errNotAllowed',
  conflict: 'errConflict',
  invalid: 'errInvalid',
  not_approved: 'errNotApproved',
  rate_limited: 'errRateLimited',
}
/** What to tell a person about a failed call. */
kit.explain = (error, loading) => {
  if (error && error.kitText) return error.kitText
  if (error?.code === 'offline') {
    return kit.say(loading ? 'errOfflineLoad' : 'errOffline')
  }
  // The runtime's own messages are written for the person, in their language.
  if (error?.code && error.message) return error.message
  return kit.say(ERRORS[error && error.code] || 'errFailed')
}
const flatten = (value) =>
  Array.isArray(value)
    ? value.map(flatten).filter(Boolean).join(' ')
    : value && typeof value === 'object'
      ? flatten(value.message ?? value.error ?? '')
      : String(value ?? '')
/** The `fields` part of an `invalid` error, keyed by field id. */
kit.fieldErrors = (table, error) => {
  const found = {}
  Object.entries((error && error.fields) || {}).forEach(([key, value]) => {
    const field = kit.fieldOf(table, key)
    if (field) found[field.id] = flatten(value) || kit.say('badValue')
  })
  return found
}
/** An error whose text is already in the person's language. */
kit.problem = (key, params) => {
  const error = new Error(kit.say(key, params))
  error.kitText = error.message
  return error
}

// ---- small shared hooks ----------------------------------------------------

const bus = {}
kit.on = (name, callback) => {
  const listeners = (bus[name] = bus[name] || new Set())
  listeners.add(callback)
  return () => listeners.delete(callback)
}
kit.emit = (name, value) =>
  [...(bus[name] || [])].forEach((callback) => callback(value))
kit.useSignal = (name) => {
  const [, tick] = useState(0)
  useEffect(() => kit.on(name, () => tick((n) => n + 1)), [name])
}

let ids = 0
kit.useId = () => useState(() => `jd-${++ids}`)[0]

kit.useMedia = (query) => {
  const list = window.matchMedia ? window.matchMedia(query) : null
  const [matches, setMatches] = useState(Boolean(list && list.matches))
  useEffect(() => {
    if (!list || !list.addEventListener) return undefined
    const update = () => setMatches(list.matches)
    update()
    list.addEventListener('change', update)
    return () => list.removeEventListener('change', update)
  }, [query])
  return matches
}
kit.setTheme = (dark) => {
  document.documentElement.dataset.jdTheme = dark ? 'dark' : 'light'
}
kit.usePhone = () => kit.useMedia('(max-width: 640px)')
kit.isRtl = () => (app().dir || document.documentElement.dir) === 'rtl'
kit.cx = (...names) => names.filter(Boolean).join(' ')

/** The app's state (`canSave`, `user`, …), current after every refresh. */
const useApp = () => {
  kit.useSignal('app')
  return app()
}

const { h, Fragment, createContext } = preact
const { useMemo, useRef, useCallback, useContext, useReducer } = hooks
Object.assign(kit, { fmt, toNumber, toText, dateParts, today, tr, useApp })
Object.assign(kit.ui, {
  h,
  Fragment,
  createContext,
  useState,
  useEffect,
  useMemo,
  useRef,
  useCallback,
  useContext,
  useReducer,
  useApp,
  usePhone: kit.usePhone,
  fmt,
  num: toNumber,
  today,
  tr,
})
