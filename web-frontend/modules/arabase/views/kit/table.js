/* global kit */
// Filters, and the table: search, filters, sorting, paging, cards on a phone.

const { preact, hooks, say, cx } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { Icon, Button, Value, EmptyState, ErrorNotice, Loading, FieldInput } =
  kit

const NO_VALUE = ''
/** The day before or after an ISO day. */
const shiftDay = (iso, days) => {
  const date = new Date(`${iso}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

/**
 * One control per field. `value` and what `onChange` hands back are lists of
 * `{ field, op, value }`, ready for `table.list({ filters })`.
 */
const Filters = ({ table, fields, value = [], onChange }) => {
  const phone = kit.usePhone()
  const prefix = kit.useId()
  const controls = kit.resolveFields(table, fields)
  const find = (field, op) =>
    value.find((item) => item.field === field.name && item.op === op)
  const get = (field, op) => find(field, op)?.value ?? NO_VALUE
  const set = (field, op, next) => {
    const rest = value.filter(
      (item) => !(item.field === field.name && item.op === op)
    )
    onChange(
      next === NO_VALUE || next === null
        ? rest
        : [...rest, { field: field.name, op, value: next }]
    )
  }

  const isTabs = ({ field, tabs }) =>
    field.type === 'single_select' &&
    (tabs ?? (field.options || []).length <= 5)
  const tabbed = controls.filter(isTabs)
  const others = controls.filter((control) => !isTabs(control))
  const active = value.filter((item) =>
    others.some(({ field }) => field.name === item.field)
  ).length

  const tabs = tabbed.map(({ field, label }) => {
    const current = String(get(field, 'equal'))
    const options = [
      { id: NO_VALUE, value: say('all') },
      ...(field.options || []),
    ]
    return h(
      'div',
      { key: field.id, class: 'jd-tabs', role: 'group', 'aria-label': label },
      options.map((option) =>
        h(
          'button',
          {
            key: option.id,
            type: 'button',
            'aria-pressed': String(current === String(option.id)),
            onClick: () => set(field, 'equal', option.id),
          },
          option.value
        )
      )
    )
  })

  const plain = (field, op, label, type, read, write) => {
    const id = `${prefix}-${field.id}-${op}`
    const current = get(field, op)
    return h(
      'div',
      { key: id, class: 'jd-field' },
      h('label', { for: id }, label),
      h('input', {
        id,
        class: 'jd-input',
        type: type === 'number' ? 'text' : type,
        inputMode: type === 'number' ? 'decimal' : undefined,
        dir: type === 'number' ? 'ltr' : current ? 'auto' : undefined,
        value: current === NO_VALUE ? '' : read ? read(current) : current,
        onChange: (event) =>
          set(
            field,
            op,
            write ? write(event.target.value) : event.target.value
          ),
      })
    )
  }
  const number = (text) => {
    const clean = kit.cleanNumber(text)
    return clean !== '' && isFinite(clean) ? clean : NO_VALUE
  }
  const control = ({ field, label }) => {
    const id = `${prefix}-${field.id}`
    if (field.type === 'single_select' || field.type === 'boolean') {
      const options =
        field.type === 'boolean'
          ? [
              { id: 'true', value: say('yes') },
              { id: 'false', value: say('no') },
            ]
          : field.options || []
      return h(
        'div',
        { key: id, class: 'jd-field' },
        h('label', { for: id }, label),
        h(
          'select',
          {
            id,
            class: 'jd-input jd-select',
            value: String(get(field, 'equal')),
            onChange: ({ target }) =>
              set(
                field,
                'equal',
                target.value === '' || field.type !== 'boolean'
                  ? target.value && Number(target.value)
                  : target.value === 'true'
              ),
          },
          h('option', { value: '' }, say('all')),
          options.map((option) =>
            h(
              'option',
              { key: option.id, value: String(option.id) },
              option.value
            )
          )
        )
      )
    }
    if (field.type === 'link_row') {
      return h(LinkFilter, {
        key: id,
        id,
        field,
        label,
        value: get(field, 'link_row_has'),
        onChange: (next) => set(field, 'link_row_has', next),
      })
    }
    if (field.type === 'date') {
      // "From" and "to" include their day; the operators do not.
      return [
        ['higher_than', 'from', 1],
        ['lower_than', 'to', -1],
      ].map(([op, word, step]) =>
        plain(
          field,
          op,
          `${label}: ${say(word)}`,
          'date',
          (day) => shiftDay(day, step),
          (day) => (day ? shiftDay(day, -step) : NO_VALUE)
        )
      )
    }
    if (field.type === 'number' || field.type === 'rating') {
      return [
        plain(
          field,
          'higher_than',
          `${label}: ${say('moreThan')}`,
          'number',
          null,
          number
        ),
        plain(
          field,
          'lower_than',
          `${label}: ${say('lessThan')}`,
          'number',
          null,
          number
        ),
      ]
    }
    return plain(field, 'contains', `${label}: ${say('contains')}`, 'text')
  }

  return h(
    'div',
    { class: 'jd-filters' },
    tabs,
    others.length > 0 &&
      h(
        'details',
        // Folded away on a phone, unless something inside is narrowing the list.
        { class: 'jd-filters__more', open: !phone || active > 0 },
        h(
          'summary',
          null,
          h(Icon, { name: 'filter', size: 18 }),
          say('filters'),
          active > 0 && h('span', { class: 'jd-count' }, active)
        ),
        h('div', { class: 'jd-filters__fields' }, others.map(control))
      ),
    active > 0 &&
      h(
        Button,
        {
          small: true,
          kind: 'ghost',
          icon: 'close',
          onClick: () => onChange([]),
        },
        say('clearFilters')
      )
  )
}

/** Filters keep only the row's id, so its name is looked up here. */
const LinkFilter = ({ id, field, label, value, onChange }) => {
  const table = kit.tableByKey(field.linkTable)
  const [name, setName] = useState('')
  useEffect(() => {
    let current = true
    if (value !== NO_VALUE && !name && table) {
      table.get(value).then(
        (row) => current && setName(kit.rowName(table, row)),
        () => {}
      )
    }
    return () => {
      current = false
    }
  }, [value])
  return h(
    'div',
    { class: 'jd-field' },
    h('label', { for: id }, label),
    h(FieldInput, {
      id,
      field,
      config: { single: true, placeholder: say('all') },
      value: value === NO_VALUE ? [] : [{ id: value, value: name }],
      onChange: (items) => {
        setName(items.length ? items[0].value : '')
        onChange(items.length ? items[0].id : NO_VALUE)
      },
    })
  )
}

const inControl = (event) =>
  event.target.closest('a, button, input, select, textarea, label')

/**
 * `{ table, columns, search, filters, where, sort, pageSize, onRowClick, action,
 *    paging, empty, onQueryChange }`.
 * `columns` and `filters` are field names or `{ field, label, render, … }`;
 * `where` is a fixed list of filters the person cannot see or remove.
 */
const Table = (props) => {
  kit.requireTable(props.table)
  return h(TableBody, props)
}

const TableBody = ({
  table,
  columns,
  search = true,
  filters = [],
  where = [],
  sort: firstSort = [],
  pageSize = 20,
  onRowClick,
  action,
  empty,
  label,
  onQueryChange,
  paging = true,
}) => {
  const phone = kit.usePhone()
  const id = kit.useId()
  const [typed, setTyped] = useState('')
  const [text, setText] = useState('')
  const [chosen, setChosen] = useState([])
  const [sort, setSort] = useState(firstSort)
  const [page, setPage] = useState(1)

  useEffect(() => {
    if (typed === text) return undefined
    const timer = setTimeout(() => {
      setText(typed)
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [typed])

  const query = { search: text, filters: [...where, ...chosen] }
  const queryKey = JSON.stringify(query)
  const { rows, count, size, loading, error, reload } = kit.useRows(table, {
    ...query,
    sort,
    page,
    size: pageSize,
  })
  useEffect(() => {
    if (onQueryChange) onQueryChange(query)
  }, [queryKey])

  const step = size || pageSize
  const pages = Math.max(1, Math.ceil(count / step))
  // The last row of the last page may be gone after a refresh.
  useEffect(() => {
    if (!loading && !error && page > pages) setPage(pages)
  }, [loading, page, pages])

  const cells = kit
    .resolveFields(table, columns || table.fields.slice(0, 6))
    .map((config, index) => {
      const { field } = config
      return {
        ...config,
        key: field ? field.id : `x${index}`,
        end: config.align
          ? config.align === 'end'
          : Boolean(field && kit.NUMBER_TYPES.includes(field.type)),
        sortable:
          field &&
          config.sortable !== false &&
          kit.SORTABLE_TYPES.includes(field.type),
      }
    })
  const show = (cell, row) =>
    cell.render
      ? cell.render(cell.field ? kit.cell(row, cell.field) : null, row)
      : h(Value, { field: cell.field, value: kit.cell(row, cell.field) })
  const opener = (row, content) =>
    onRowClick
      ? h(
          'button',
          { type: 'button', class: 'jd-open', onClick: () => onRowClick(row) },
          content
        )
      : content

  const current = sort[0] || {}
  const sortBy = (name, dir) => {
    setSort(name ? [{ field: name, dir }] : [])
    setPage(1)
  }
  const flip = (cell) =>
    sortBy(
      cell.field.name,
      current.field === cell.field.name && current.dir === 'asc'
        ? 'desc'
        : 'asc'
    )

  const narrowed = Boolean(text || chosen.length)
  const clear = () => {
    setTyped('')
    setText('')
    setChosen([])
    setPage(1)
  }
  const sortables = cells.filter((cell) => cell.sortable)

  const body = () => {
    if (error && !rows.length) return h(ErrorNotice, { error, onRetry: reload })
    if (loading && !rows.length) return h(Loading, { rows: 5 })
    if (!rows.length && narrowed) {
      return h(EmptyState, {
        icon: 'search',
        title: say('noMatches'),
        text: say('noMatchesHint'),
        action: h(Button, { onClick: clear }, say('clearFilters')),
      })
    }
    if (!rows.length) {
      return (
        empty ||
        h(EmptyState, { title: say('noRows'), text: say('noRowsHint') })
      )
    }
    return phone ? cards() : grid()
  }

  const cards = () => {
    const [first, ...rest] = cells
    return h(
      'ul',
      { class: 'jd-cards', 'aria-label': label },
      rows.map((row) =>
        h(
          'li',
          { key: row.id, class: onRowClick ? 'is-open' : '' },
          h('div', { class: 'jd-cards__title' }, opener(row, show(first, row))),
          h(
            'dl',
            null,
            rest
              .filter((cell) => cell.phone !== false)
              .map((cell) =>
                h(
                  'div',
                  { key: cell.key },
                  h('dt', null, cell.label),
                  h('dd', null, show(cell, row))
                )
              )
          )
        )
      )
    )
  }

  const grid = () =>
    h(
      'div',
      { class: 'jd-table__scroll' },
      h(
        'table',
        { 'aria-label': label },
        h(
          'thead',
          null,
          h(
            'tr',
            null,
            cells.map((cell) => {
              const on = cell.sortable && current.field === cell.field.name
              return h(
                'th',
                {
                  key: cell.key,
                  scope: 'col',
                  class: cell.end ? 'is-end' : '',
                  'aria-sort': on
                    ? current.dir === 'desc'
                      ? 'descending'
                      : 'ascending'
                    : undefined,
                },
                cell.sortable
                  ? h(
                      'button',
                      { type: 'button', onClick: () => flip(cell) },
                      cell.label,
                      h(
                        'span',
                        { class: cx('jd-sort', on && 'is-on') },
                        h(Icon, {
                          name: on && current.dir === 'desc' ? 'down' : 'up',
                          size: 14,
                        })
                      )
                    )
                  : cell.label
              )
            })
          )
        ),
        h(
          'tbody',
          null,
          rows.map((row) =>
            h(
              'tr',
              {
                key: row.id,
                class: onRowClick ? 'is-open' : '',
                onClick:
                  onRowClick &&
                  ((event) => !inControl(event) && onRowClick(row)),
              },
              cells.map((cell, index) =>
                h(
                  'td',
                  { key: cell.key, class: cell.end ? 'is-end' : '' },
                  index ? show(cell, row) : opener(row, show(cell, row))
                )
              )
            )
          )
        )
      )
    )

  return h(
    'div',
    { class: 'jd-table' },
    (search || action) &&
      h(
        'div',
        { class: 'jd-toolbar' },
        search &&
          h(
            'label',
            { class: 'jd-search' },
            h(Icon, { name: 'search', size: 18 }),
            h('input', {
              type: 'search',
              class: 'jd-input',
              // `auto` on an empty field would read left to right.
              dir: typed ? 'auto' : undefined,
              'aria-label': say('search'),
              placeholder: typeof search === 'string' ? search : say('search'),
              value: typed,
              onInput: (event) => setTyped(event.target.value),
            })
          ),
        phone &&
          sortables.length > 0 &&
          h(
            'select',
            {
              class: 'jd-input jd-select',
              'aria-label': say('sortBy'),
              value: current.field
                ? `${current.dir || 'asc'}:${current.field}`
                : '',
              onChange: ({ target }) =>
                sortBy(
                  target.value.slice(target.value.indexOf(':') + 1),
                  target.value.split(':')[0]
                ),
            },
            h('option', { value: '' }, say('defaultOrder')),
            sortables.flatMap((cell) =>
              ['asc', 'desc'].map((dir) =>
                h(
                  'option',
                  { key: dir + cell.key, value: `${dir}:${cell.field.name}` },
                  `${cell.label}: ${say(dir === 'asc' ? 'ascending' : 'descending')}`
                )
              )
            )
          ),
        action
      ),
    filters.length > 0 &&
      h(Filters, {
        table,
        fields: filters,
        value: chosen,
        onChange: (next) => {
          setChosen(next)
          setPage(1)
        },
      }),
    error && rows.length > 0 && h(ErrorNotice, { error, onRetry: reload }),
    h(
      'div',
      {
        class: cx('jd-table__body', loading && rows.length && 'is-loading'),
        'aria-busy': loading ? 'true' : undefined,
      },
      body()
    ),
    paging &&
      h(
        'div',
        { class: 'jd-pager' },
        h(
          'span',
          { id, role: 'status' },
          rows.length > 0 &&
            say('pageOf', {
              from: kit.fmt.number((page - 1) * step + 1),
              to: kit.fmt.number((page - 1) * step + rows.length),
              count: kit.fmt.number(count),
            })
        ),
        pages > 1 &&
          h(
            Fragment,
            null,
            h(
              Button,
              {
                small: true,
                icon: 'back',
                disabled: page <= 1,
                onClick: () => setPage(page - 1),
              },
              say('previous')
            ),
            h(
              Button,
              {
                small: true,
                icon: 'next',
                disabled: page >= pages,
                onClick: () => setPage(page + 1),
              },
              say('next')
            )
          )
      )
  )
}

Object.assign(kit.ui, { Table, Filters })
