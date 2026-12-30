import moment from '@jadawel/modules/core/moment'

/**
 * Dashboard filters on the client (docs/DASHBOARD_FILTERS.md).
 *
 * A viewer's values live in the page's address and in the dashboard store, by
 * filter widget id. The server decides what they do; everything here is about
 * reading and writing them. The types, their comparisons and the fields they can
 * read are the same lists as `backend/src/arabase/dashboard/filters/types.py`.
 *
 * A value is a list of names for a choice, a string for a text, a number or a
 * day ("2026-12-30"), and `{ from, to }` for a range, of which one side may be null.
 */
export const FILTER_TYPES = [
  {
    value: 'choice',
    icon: 'iconoir-list-select',
    operators: ['any_of', 'is'],
    size: { width: 3, height: 1 },
  },
  {
    value: 'text',
    icon: 'iconoir-text',
    operators: ['contains', 'is'],
    size: { width: 3, height: 1 },
  },
  {
    value: 'number',
    icon: 'jadawel-icon-hashtag',
    operators: ['between', 'is', 'at_least', 'at_most'],
    size: { width: 3, height: 1 },
  },
  {
    value: 'date',
    icon: 'iconoir-calendar',
    operators: ['between', 'is'],
    size: { width: 4, height: 1 },
  },
]

export const MAX_TEXT_LENGTH = 255
const MAX_CHOICES = 200

const TYPE_BY_FIELD_TYPE = {
  single_select: 'choice',
  multiple_select: 'choice',
  boolean: 'choice',
  text: 'text',
  long_text: 'text',
  url: 'text',
  email: 'text',
  phone_number: 'text',
  number: 'number',
  rating: 'number',
  autonumber: 'number',
  date: 'date',
  created_on: 'date',
  last_modified: 'date',
}

const TYPE_BY_FORMULA_TYPE = {
  text: 'text',
  char: 'text',
  url: 'text',
  number: 'number',
  date: 'date',
  boolean: 'choice',
}

/** The filter type that can read a field, or null when none can. */
export const filterTypeForField = (field) =>
  (['formula', 'count', 'rollup'].includes(field.type)
    ? TYPE_BY_FORMULA_TYPE[field.formula_type]
    : TYPE_BY_FIELD_TYPE[field.type]) || null

export const isFilterWidget = (widget) => widget?.type === 'filter'

export const isRange = (widget) =>
  widget.operator === 'between' &&
  ['number', 'date'].includes(widget.filter_type)

/** The ids of the widgets a filter changes right now, as the server tells. */
export const linkedWidgetIds = (widget) => widget?.link_state?.widget_ids || []

/**
 * The widgets to read again when the filter's value changes. That includes the ones it
 * is linked to but can't change: the server refuses their data while the filter is set,
 * so that nobody takes unfiltered numbers for filtered ones.
 */
export const affectedWidgetIds = (widget) => [
  ...linkedWidgetIds(widget),
  ...(widget?.link_state?.unavailable_widget_ids || []),
]

const latinDigits = (text) =>
  text
    .replace(/[\u0660-\u0669]/g, (digit) => digit.charCodeAt(0) - 0x0660)
    .replace(/[\u06F0-\u06F9]/g, (digit) => digit.charCodeAt(0) - 0x06f0)

/**
 * Reads a number the way people type it: Arabic digits, the Arabic decimal and
 * thousands separators and "1,250.5" all work.
 *
 * @return the number as a string, null when empty, undefined when it is no number.
 */
export const parseNumber = (value) => {
  const text = latinDigits(String(value ?? ''))
    .replace(/\u066B/g, '.')
    .replace(/[\u066C,\s]/g, '')
  if (text === '') {
    return null
  }
  return /^[+-]?(\d+\.?\d*|\.\d+)$/.test(text) && text.length <= 40
    ? text.replace(/^\+/, '')
    : undefined
}

/**
 * Reads a day written in the filter's own format, or as 2026-12-30.
 *
 * @return the day as "YYYY-MM-DD", null when empty, undefined when it is no day.
 */
export const parseDay = (value, momentFormat = 'YYYY-MM-DD') => {
  const text = latinDigits(String(value ?? '')).trim()
  if (text === '') {
    return null
  }
  const day = moment.utc(text, [momentFormat, 'YYYY-MM-DD'], 'en', true)
  return day.isValid() && day.year() >= 1000 && day.year() <= 9000
    ? day.locale('en').format('YYYY-MM-DD')
    : undefined
}

const isAfter = (type, from, to) =>
  type === 'number' ? Number(from) > Number(to) : from > to

/**
 * The value as this filter can use it now, or null when there is none. An address
 * may hold anything, and an editor may have changed the filter since the value was
 * picked: what no longer fits is left out rather than sent. So is the value of a filter
 * that can't change any widget, whose control is off and must not look set.
 */
export const usableValue = (widget, value) => {
  const type = widget.filter_type
  if (
    value === null ||
    value === undefined ||
    linkedWidgetIds(widget).length === 0
  ) {
    return null
  }

  if (type === 'choice') {
    const offered = (widget.link_state?.options || []).map((o) => o.value)
    const names = (Array.isArray(value) ? value : [value]).filter(
      (name, index, all) =>
        offered.includes(name) && all.indexOf(name) === index
    )
    const limit = widget.operator === 'is' ? 1 : MAX_CHOICES
    return names.length > 0 ? names.slice(0, limit) : null
  }

  if (type === 'text') {
    return typeof value === 'string' && value.trim() !== ''
      ? value.replaceAll('\u0000', '').slice(0, MAX_TEXT_LENGTH)
      : null
  }

  const parse = type === 'number' ? parseNumber : (day) => parseDay(day)
  if (!isRange(widget)) {
    return typeof value === 'string' ? (parse(value) ?? null) : null
  }
  if (typeof value !== 'object' || Array.isArray(value)) {
    return null
  }
  const from = parse(value.from) ?? null
  const to = parse(value.to) ?? null
  if (
    (from === null && to === null) ||
    (from !== null && to !== null && isAfter(type, from, to))
  ) {
    return null
  }
  return { from, to }
}

const RANGE_SEPARATOR = '..'
const addressKey = (widgetId) => `filter_${widgetId}`

/** The values an address holds, for the filters that are on the dashboard. */
export const readAddress = (widgets, query = {}) => {
  const values = {}
  widgets.filter(isFilterWidget).forEach((widget) => {
    let raw = query[addressKey(widget.id)]
    if (raw === undefined || raw === null) {
      return
    }
    if (widget.filter_type !== 'choice' && Array.isArray(raw)) {
      raw = raw[0]
    }
    if (isRange(widget)) {
      const [from, to] = String(raw).split(RANGE_SEPARATOR)
      raw = { from: from || null, to: to || null }
    }
    const value = usableValue(widget, raw)
    if (value !== null) {
      values[widget.id] = value
    }
  })
  return values
}

/** The address query with these values in it and everything else kept. */
export const writeAddress = (values, query = {}) => {
  const others = Object.fromEntries(
    Object.entries(query).filter(([key]) => !/^filter_\d+$/.test(key))
  )
  Object.entries(values).forEach(([widgetId, value]) => {
    others[addressKey(widgetId)] =
      typeof value === 'object' && !Array.isArray(value)
        ? `${value.from ?? ''}${RANGE_SEPARATOR}${value.to ?? ''}`
        : value
  })
  return others
}

/** The body of a dispatch request: empty as long as nothing is filtered. */
export const dispatchBody = (values) => {
  if (Object.keys(values).length === 0) {
    return {}
  }
  const body = { filters: values }
  // The server renders the page for a visitor whose timezone it doesn't know.
  if (!import.meta.server) {
    body.timezone = moment.tz.guess()
  }
  return body
}
