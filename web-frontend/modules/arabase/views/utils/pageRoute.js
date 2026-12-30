/**
 * An interactive page's own screen, kept in the address as `?screen=<key>` and
 * `p_<name>=<value>`. The page asks for a screen; only this module decides what
 * ends up in the address, so a page can never send Jadawel anywhere else.
 */
const SCREEN_PARAM = 'screen'
const PARAM_PREFIX = 'p_'
const PARAM_NAME = /^[A-Za-z][A-Za-z0-9_-]{0,39}$/
const WHOLE_NUMBER = /^-?(0|[1-9]\d{0,14})$/

export const MAX_PARAMS = 10
export const MAX_PARAM_LENGTH = 200

/**
 * An address holds text only. Whole numbers are given back as numbers, so
 * `go('invoices', { customer: 5 })` reads the same after a reload.
 */
function readValue(text) {
  return WHOLE_NUMBER.test(text) ? Number(text) : text
}

export function normaliseParams(params) {
  const result = {}
  if (!params || typeof params !== 'object' || Array.isArray(params)) {
    return result
  }
  for (const [name, value] of Object.entries(params)) {
    if (Object.keys(result).length === MAX_PARAMS) {
      break
    }
    const text = ['string', 'number', 'boolean'].includes(typeof value)
      ? String(value)
      : ''
    if (PARAM_NAME.test(name) && text && text.length <= MAX_PARAM_LENGTH) {
      result[name] = readValue(text)
    }
  }
  return result
}

/** The page's route in an address: `{ screen, params }`. */
export function readPageRoute(query, screens) {
  const keys = screens.map((screen) => screen.key)
  const screen = keys.includes(query[SCREEN_PARAM])
    ? query[SCREEN_PARAM]
    : (keys[0] ?? null)
  const params = {}
  for (const [name, value] of Object.entries(query)) {
    if (name.startsWith(PARAM_PREFIX)) {
      params[name.slice(PARAM_PREFIX.length)] = value
    }
  }
  return { screen, params: screen === null ? {} : normaliseParams(params) }
}

/** Only the page's own part of an address. */
export function pageRouteQuery(query) {
  return Object.fromEntries(
    Object.entries(query).filter(
      ([name]) => name === SCREEN_PARAM || name.startsWith(PARAM_PREFIX)
    )
  )
}

/** The same address with another screen in it; everything else is kept. */
export function writePageRoute(query, { screen, params }) {
  const result = {}
  for (const [name, value] of Object.entries(query)) {
    if (name !== SCREEN_PARAM && !name.startsWith(PARAM_PREFIX)) {
      result[name] = value
    }
  }
  result[SCREEN_PARAM] = screen
  for (const [name, value] of Object.entries(params)) {
    result[PARAM_PREFIX + name] = String(value)
  }
  return result
}

export function isSamePageRoute(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}
