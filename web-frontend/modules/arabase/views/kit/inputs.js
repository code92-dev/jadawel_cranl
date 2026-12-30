/* global kit */
// One control per field type, all with the same props:
// { field, value, onChange, id, invalid, describedBy, disabled, config }.
// `value` is the form's own version of a cell; `toInput` and `toWrite` convert.

const { preact, hooks, say, cx } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { Icon, Button, IconButton } = kit

const ARABIC_DIGITS = '٠١٢٣٤٥٦٧٨٩'
/** `١٬٢٥٠٫٥`, `1,250.5` and ` 1250.5 ` all become `1250.5`. */
kit.cleanNumber = (text) =>
  String(text ?? '')
    .replace(/[٠-٩]/g, (digit) => ARABIC_DIGITS.indexOf(digit))
    .replace(/٫/g, '.')
    .replace(/[\s,٬\u200e\u200f]/g, '')
const isNumber = (text) => /^-?(\d+\.?\d*|\.\d+)$/.test(text)
const isNumeric = (field) => field.type === 'number' || field.type === 'rating'

const hasTime = (field, value) =>
  Boolean(field.includeTime || String(value || '').includes('T'))
const localTime = (value) => {
  const parts = kit.dateParts(value)
  if (!parts) return ''
  const day = `${parts.y}-${parts.m}-${parts.d}`
  return `${day}T${parts.time || '00:00'}`
}

/** A cell value as the form holds it. */
kit.toInput = (field, value) => {
  if (field.type === 'boolean') return Boolean(value)
  if (field.type === 'link_row' || field.type === 'multiple_select') {
    return (Array.isArray(value) ? value : value ? [value] : []).map((item) =>
      typeof item === 'object' ? item : { id: item }
    )
  }
  if (field.type === 'single_select') {
    if (value === null || value === undefined || value === '') return ''
    if (typeof value === 'object') return String(value.id)
    const option = (field.options || []).find(
      (item) => item.id === value || item.value === value
    )
    return option ? String(option.id) : ''
  }
  if (field.type === 'date') {
    if (!value) return ''
    return hasTime(field, value) ? localTime(value) : String(value).slice(0, 10)
  }
  return value === null || value === undefined ? '' : String(value)
}

/** The form's value as the runtime wants it. */
kit.toWrite = (field, input) => {
  if (field.type === 'boolean') return input
  if (Array.isArray(input)) return input.map((item) => item.id)
  if (input === '') {
    return ['text', 'long_text', 'email', 'url', 'phone_number'].includes(
      field.type
    )
      ? ''
      : null
  }
  if (field.type === 'single_select') return Number(input)
  if (isNumeric(field)) return kit.cleanNumber(input)
  if (field.type === 'date' && input.includes('T')) {
    return new Date(input).toISOString()
  }
  return input
}

/** Two form values that would be written the same. */
kit.sameInput = (field, a, b) => {
  const norm = (value) => {
    const written = kit.toWrite(field, value)
    if (Array.isArray(written)) return [...written].sort().join()
    if (isNumeric(field) && isNumber(String(written))) return Number(written)
    return written
  }
  return norm(a) === norm(b)
}

/** The first thing wrong with an input, or ''. */
kit.checkInput = (field, input, required) => {
  const empty = Array.isArray(input) ? !input.length : input === ''
  if (empty) return required ? say('required') : ''
  if (isNumeric(field) && !isNumber(kit.cleanNumber(input)))
    return say('badNumber')
  if (field.type === 'email' && !/^\S+@\S+\.\S+$/.test(input))
    return say('badEmail')
  if (field.type === 'date' && isNaN(new Date(input))) return say('badDate')
  return ''
}

const common = ({ id, invalid, describedBy, disabled }) => ({
  id,
  disabled,
  'aria-invalid': invalid ? 'true' : undefined,
  'aria-describedby': describedBy || undefined,
})

const TextInput = (props) => {
  const { field, value, onChange, config = {} } = props
  const long = field.type === 'long_text' || config.multiline
  const ltr = ['email', 'url', 'phone_number'].includes(field.type)
  const kinds = { email: 'email', url: 'url', phone_number: 'tel' }
  return h(long ? 'textarea' : 'input', {
    ...common(props),
    class: 'jd-input',
    value,
    rows: long ? config.rows || 4 : undefined,
    type: long ? undefined : kinds[field.type] || 'text',
    // `auto` on an empty field would read left to right.
    dir: ltr ? 'ltr' : value ? 'auto' : undefined,
    autocomplete: 'off',
    placeholder: config.placeholder,
    onInput: (event) => onChange(event.target.value),
  })
}

const NumberInput = (props) =>
  h('input', {
    ...common(props),
    class: 'jd-input jd-input--number',
    type: 'text',
    inputMode: 'decimal',
    dir: 'ltr',
    autocomplete: 'off',
    value: props.value,
    placeholder: props.config?.placeholder,
    onInput: (event) => props.onChange(event.target.value),
    // Show the digits that will be saved.
    onBlur: (event) => {
      const clean = kit.cleanNumber(event.target.value)
      if (isNumber(clean) && clean !== event.target.value) props.onChange(clean)
    },
  })

const DateInput = (props) =>
  h('input', {
    ...common(props),
    class: 'jd-input',
    type:
      hasTime(props.field, props.value) || props.config?.time
        ? 'datetime-local'
        : 'date',
    value: props.value,
    onInput: (event) => props.onChange(event.target.value),
  })

const Toggle = (props) =>
  h(
    'label',
    { class: 'jd-toggle' },
    h('input', {
      ...common(props),
      type: 'checkbox',
      role: 'switch',
      checked: props.value,
      onChange: (event) => props.onChange(event.target.checked),
    }),
    h('span', null, say(props.value ? 'yes' : 'no'))
  )

const SelectInput = (props) =>
  h(
    'select',
    {
      ...common(props),
      class: 'jd-input jd-select',
      value: props.value,
      onChange: (event) => props.onChange(event.target.value),
    },
    h('option', { value: '' }, props.config?.placeholder || say('choose')),
    (props.field.options || []).map((option) =>
      h('option', { key: option.id, value: String(option.id) }, option.value)
    )
  )

const MultiSelect = (props) => {
  const chosen = new Set(props.value.map((item) => item.id))
  return h(
    'div',
    { ...common(props), class: 'jd-choices', role: 'group', tabIndex: -1 },
    (props.field.options || []).map((option) =>
      h(
        'label',
        {
          key: option.id,
          class: cx('jd-chip', chosen.has(option.id) && 'is-on'),
        },
        h('input', {
          type: 'checkbox',
          checked: chosen.has(option.id),
          disabled: props.disabled,
          onChange: (event) =>
            props.onChange(
              event.target.checked
                ? [...props.value, option]
                : props.value.filter((item) => item.id !== option.id)
            ),
        }),
        option.value
      )
    )
  )
}

const PICK_SIZE = 20

/**
 * Chooses rows of another table with a search. The list opens in the flow of the
 * form rather than over it, so no dialog or phone edge can cut it off.
 */
const LinkInput = (props) => {
  const { field, value, onChange, id, disabled, config = {} } = props
  const single = config.single ?? field.multiple === false
  const table = kit.tableByKey(field.linkTable)
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [state, setState] = useState({ rows: [], count: 0, loading: true })
  const [active, setActive] = useState(0)
  const box = useRef(null)
  const input = useRef(null)

  useEffect(() => {
    if (!open || !table) return undefined
    let current = true
    setState((old) => ({ ...old, loading: true, error: null }))
    const timer = setTimeout(
      () =>
        table.list({ search: text, page: 1, size: PICK_SIZE }).then(
          (result) => {
            if (!current) return
            setState({ ...result, loading: false })
            setActive(0)
          },
          (error) =>
            current && setState({ rows: [], count: 0, loading: false, error })
        ),
      text ? 250 : 0
    )
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [open, text])

  if (!table) {
    return h(
      'p',
      { class: 'jd-muted', id },
      value.length ? kit.toText(value) : say('noTable')
    )
  }

  const chosen = new Set(value.map((item) => item.id))
  const options = state.rows.filter((row) => single || !chosen.has(row.id))
  const pick = (row) => {
    if (!row) return
    const item = { id: row.id, value: kit.rowName(table, row) }
    onChange(single ? [item] : [...value, item])
    setText('')
    if (single) setOpen(false)
  }
  const showInput = !single || !value.length || open
  const onKeyDown = (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) return setOpen(true)
      const step = event.key === 'ArrowDown' ? 1 : -1
      setActive((active + step + options.length) % (options.length || 1))
    } else if (event.key === 'Enter') {
      // Never submit the form from inside the picker.
      event.preventDefault()
      if (open) pick(options[active])
    } else if (event.key === 'Escape' && open) {
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
    }
  }
  const onFocusOut = (event) => {
    if (!box.current.contains(event.relatedTarget)) setOpen(false)
  }

  return h(
    'div',
    { class: 'jd-link', ref: box, onFocusOut },
    value.length > 0 &&
      h(
        'ul',
        { class: 'jd-link__chosen' },
        value.map((item) =>
          h(
            'li',
            { key: item.id },
            h('bdi', null, item.value || `#${item.id}`),
            !disabled &&
              h(IconButton, {
                icon: 'close',
                label: say('remove', { name: item.value || item.id }),
                onClick: () => {
                  onChange(value.filter((other) => other.id !== item.id))
                  setTimeout(() => input.current && input.current.focus())
                },
              })
          )
        )
      ),
    showInput &&
      !disabled &&
      h(
        'div',
        { class: 'jd-link__search' },
        h(Icon, { name: 'search', size: 18 }),
        h('input', {
          ...common(props),
          ref: input,
          class: 'jd-input',
          type: 'text',
          role: 'combobox',
          autocomplete: 'off',
          'aria-expanded': String(open),
          'aria-controls': `${id}-list`,
          'aria-autocomplete': 'list',
          'aria-activedescendant':
            open && options[active] ? `${id}-${options[active].id}` : undefined,
          placeholder: config.placeholder || say('chooseLink'),
          value: text,
          onFocus: () => setOpen(true),
          onClick: () => setOpen(true),
          onInput: (event) => {
            setText(event.target.value)
            setOpen(true)
          },
          onKeyDown,
        })
      ),
    open &&
      h(
        'div',
        { class: 'jd-link__panel' },
        h(
          'ul',
          { id: `${id}-list`, role: 'listbox', 'aria-label': field.name },
          options.map((row, index) =>
            h(
              'li',
              {
                key: row.id,
                id: `${id}-${row.id}`,
                role: 'option',
                'aria-selected': String(index === active),
                class: index === active ? 'is-active' : '',
                // Before the input loses focus, or the list would close first.
                onMouseDown: (event) => {
                  event.preventDefault()
                  pick(row)
                },
                onMouseEnter: () => setActive(index),
              },
              h('bdi', null, kit.rowName(table, row))
            )
          )
        ),
        h(
          'p',
          { class: 'jd-link__note', role: 'status' },
          state.error
            ? kit.explain(state.error, true)
            : state.loading && !options.length
              ? say('loading')
              : !options.length
                ? say(text ? 'noMatches' : 'noRows')
                : state.count > state.rows.length
                  ? say('typeMore')
                  : ''
        )
      )
  )
}

const INPUTS = {
  number: NumberInput,
  rating: NumberInput,
  date: DateInput,
  boolean: Toggle,
  single_select: SelectInput,
  multiple_select: MultiSelect,
  link_row: LinkInput,
}
kit.FieldInput = (props) => h(INPUTS[props.field.type] || TextInput, props)

/** Label, control, hint and error of one field, tied together for a reader. */
kit.FieldRow = ({ label, hint, error, required, id, full, children }) => {
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`]
    .filter(Boolean)
    .join(' ')
  return h(
    'div',
    { class: cx('jd-field', full && 'is-full', error && 'is-invalid') },
    h(
      'label',
      { for: id },
      label,
      required &&
        h('span', { class: 'jd-field__star', 'aria-hidden': 'true' }, ' *')
    ),
    children(describedBy),
    hint && h('p', { id: `${id}-hint`, class: 'jd-field__hint' }, hint),
    error &&
      h(
        'p',
        { id: `${id}-error`, class: 'jd-field__error' },
        h(Icon, { name: 'alert', size: 16 }),
        error
      )
  )
}
