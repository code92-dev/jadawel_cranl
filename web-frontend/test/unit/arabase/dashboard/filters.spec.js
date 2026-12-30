import {
  dispatchBody,
  filterTypeForField,
  parseDay,
  parseNumber,
  readAddress,
  usableValue,
  writeAddress,
} from '@jadawel/modules/arabase/dashboard/filters'

const filter = (filterType, operator, values = {}) => ({
  id: 5,
  type: 'filter',
  filter_type: filterType,
  operator,
  link_state: {
    widget_ids: [1],
    options: [{ value: 'Open' }, { value: 'Closed, late' }],
  },
  ...values,
})

describe('dashboard filter values', () => {
  test('numbers are read as people type them, in either script', () => {
    expect(parseNumber('1,250.5')).toBe('1250.5')
    expect(parseNumber('١٬٢٥٠٫٥')).toBe('1250.5')
    expect(parseNumber('-3')).toBe('-3')
    expect(parseNumber(' ')).toBe(null)
    expect(parseNumber('12a')).toBe(undefined)
    expect(parseNumber('1e9')).toBe(undefined)
  })

  test('days are read in the format of the filter', () => {
    expect(parseDay('05/02/2026', 'DD/MM/YYYY')).toBe('2026-02-05')
    expect(parseDay('05/02/2026', 'MM/DD/YYYY')).toBe('2026-05-02')
    expect(parseDay('٠٥/٠٢/٢٠٢٦', 'DD/MM/YYYY')).toBe('2026-02-05')
    expect(parseDay('2026-02-05', 'DD/MM/YYYY')).toBe('2026-02-05')
    expect(parseDay('31/02/2026', 'DD/MM/YYYY')).toBe(undefined)
    expect(parseDay('')).toBe(null)
  })

  test.each([
    [filter('choice', 'any_of'), ['Open', 'Closed, late']],
    [filter('choice', 'is'), ['Open']],
    [filter('text', 'contains'), 'a..b & c'],
    [filter('number', 'is'), '-1.5'],
    [filter('number', 'between'), { from: '-1.5', to: null }],
    [filter('date', 'between'), { from: '2026-01-01', to: '2026-01-31' }],
    [filter('date', 'between'), { from: null, to: '2026-01-31' }],
  ])('a value survives the address %#', (widget, value) => {
    const query = writeAddress({ 5: value }, {})
    expect(readAddress([widget], query)).toEqual({ 5: value })
  })

  test('the address keeps everything that is not a filter', () => {
    const query = { tab: 'a', filter_5: 'old', filter_9: 'gone' }
    expect(writeAddress({ 5: 'new' }, query)).toEqual({
      tab: 'a',
      filter_5: 'new',
    })
    expect(writeAddress({}, query)).toEqual({ tab: 'a' })
  })

  test('what an address holds that does not fit the filter is left out', () => {
    const read = (widget, raw) => readAddress([widget], { filter_5: raw })[5]
    expect(read(filter('choice', 'any_of'), ['Open', 'Nope'])).toEqual(['Open'])
    expect(read(filter('choice', 'any_of'), 'Nope')).toBe(undefined)
    expect(read(filter('choice', 'is'), ['Open', 'Closed, late'])).toEqual([
      'Open',
    ])
    expect(read(filter('number', 'is'), 'abc')).toBe(undefined)
    expect(read(filter('number', 'between'), '9..1')).toBe(undefined)
    expect(read(filter('date', 'is'), 'yesterday')).toBe(undefined)
    expect(read(filter('text', 'contains'), ' ')).toBe(undefined)
    expect(read(filter('text', 'contains'), null)).toBe(undefined)
  })

  test('a value of another kind is not used after the filter changed', () => {
    expect(usableValue(filter('date', 'is'), ['Open'])).toBe(null)
    expect(usableValue(filter('number', 'between'), '5')).toBe(null)
    expect(usableValue(filter('text', 'is'), { from: '1', to: null })).toBe(
      null
    )
  })

  test('the request is empty until something is filtered', () => {
    expect(dispatchBody({})).toEqual({})
    const body = dispatchBody({ 5: 'x' })
    expect(body.filters).toEqual({ 5: 'x' })
    expect(typeof body.timezone).toBe('string')
  })

  test('formula fields filter as what they return', () => {
    expect(filterTypeForField({ type: 'single_select' })).toBe('choice')
    expect(filterTypeForField({ type: 'formula', formula_type: 'date' })).toBe(
      'date'
    )
    expect(filterTypeForField({ type: 'formula', formula_type: 'array' })).toBe(
      null
    )
    expect(filterTypeForField({ type: 'link_row' })).toBe(null)
  })
})
