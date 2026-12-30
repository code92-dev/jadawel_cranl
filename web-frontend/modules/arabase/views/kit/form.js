/* global kit */
// The form: adds or edits one row, and settles a clash with somebody else.

const { preact, hooks, say, cx, jadawel } = kit
const { h } = preact
const { useState, useEffect, useRef } = hooks
const { Button, Notice, Value, FieldInput, FieldRow, toast } = kit

const canWrite = (field) =>
  !field.readOnly && kit.WRITABLE_TYPES.includes(field.type)

/** Turn `fields` (names or `{ field, label, … }`) into controls to show. */
const resolve = (table, fields) =>
  kit
    .resolveFields(table, fields || table.fields.filter(canWrite))
    .map((config) => ({
      ...config,
      fixed: Boolean(config.readOnly) || !canWrite(config.field),
    }))

const newRequestId = () =>
  window.crypto && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`

/**
 * `{ table, row?, fields?, values?, validate?, onSaved, onCancel, submitLabel }`.
 * With `row` it edits and sends only what changed; without it, it adds, starting
 * from `values`. `validate(values)` returns `{ 'Field name': 'message' }`.
 */
const Form = (props) => {
  kit.requireTable(props.table)
  // Another row is another form: nothing typed for one may land in the other.
  return h(FormBody, { ...props, key: props.row ? props.row.id : 'new' })
}

const FormBody = ({
  table,
  row: givenRow,
  fields,
  values: defaults = {},
  validate,
  onSaved,
  onCancel,
  submitLabel,
}) => {
  const app = kit.useApp()
  const controls = resolve(table, fields)
  const prefix = kit.useId()
  const form = useRef(null)
  const dialog = kit.useDialog()

  // The row as it was when editing began. A refresh must not replace it: the
  // version it carries is what lets the server notice somebody else's change.
  const [base, setBase] = useState(givenRow || null)
  const start = (row) =>
    Object.fromEntries(
      controls.map(({ field }) => {
        const wanted = defaults[field.name] ?? defaults[`field_${field.id}`]
        return [
          field.id,
          kit.toInput(field, row ? kit.cell(row, field) : wanted),
        ]
      })
    )
  const [values, setValues] = useState(() => start(base))
  const [errors, setErrors] = useState({})
  const [failure, setFailure] = useState(null)
  const [conflict, setConflict] = useState(null)
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)
  const attempt = useRef({ key: '', id: '' })

  const editable = controls.filter((control) => !control.fixed)
  const initial = start(base)
  const changed = editable.filter(
    ({ field }) => !kit.sameInput(field, values[field.id], initial[field.id])
  )
  const isDirty = changed.length > 0
  useEffect(() => {
    if (dialog) dialog.focusFirst()
  }, [])
  useEffect(() => {
    if (dialog) dialog.setDirty(isDirty)
  }, [isDirty])

  const right = base ? 'edit' : 'add'
  const allowed =
    app.canSave !== false && Boolean(table.can && table.can[right])

  const set = (field, value) => {
    setValues((old) => ({ ...old, [field.id]: value }))
    setErrors((old) => ({ ...old, [field.id]: '' }))
  }
  const focusFirstError = () =>
    setTimeout(() => {
      const bad = form.current?.querySelector('[aria-invalid="true"]')
      if (bad) bad.focus()
    })

  const save = async (target, current, picked) => {
    if (busy.current) return
    const found = {}
    editable.forEach(({ field, required }) => {
      const problem = kit.checkInput(field, current[field.id], required)
      if (problem) found[field.id] = problem
    })
    if (validate) {
      const named = Object.fromEntries(
        editable.map(({ field }) => [
          field.name,
          kit.toWrite(field, current[field.id]),
        ])
      )
      const more = kit.fieldErrors(table, { fields: validate(named) || {} })
      Object.keys(more).forEach((id) => (found[id] = found[id] || more[id]))
    }
    setErrors(found)
    if (Object.keys(found).length) {
      setConflict(null)
      setFailure({ kitText: say('fixFields') })
      return focusFirstError()
    }

    const before = start(target)
    const write = Object.fromEntries(
      editable
        .filter(({ field }) =>
          target && !picked
            ? !kit.sameInput(field, current[field.id], before[field.id])
            : !picked || picked.includes(field.id)
        )
        .map(({ field }) => [
          `field_${field.id}`,
          kit.toWrite(field, current[field.id]),
        ])
    )
    const finish = (row) => {
      if (dialog) dialog.setDirty(false)
      if (onSaved) onSaved(row)
    }
    if (target && !Object.keys(write).length) return finish(target)

    // The same content sent again after a lost connection is the same request.
    const key = JSON.stringify([target && target.version, write])
    if (attempt.current.key !== key) {
      attempt.current = { key, id: newRequestId() }
    }
    const options = { requestId: attempt.current.id }
    busy.current = true
    setSaving(true)
    setFailure(null)
    try {
      const saved = target
        ? await table.update(target, write, options)
        : await table.create(write, options)
      attempt.current = { key: '', id: '' }
      setConflict(null)
      if (target) {
        setBase(saved)
        setValues(start(saved))
      } else {
        setValues(start(null))
      }
      toast(say('saved'))
      finish(saved)
    } catch (error) {
      if (error && error.code === 'conflict' && error.current && target) {
        setConflict(clash(target, error.current, current))
      } else {
        // The form already holds the merged values, so it can take over again.
        setConflict(null)
        const named = kit.fieldErrors(table, error)
        setErrors(named)
        setFailure(
          Object.keys(named).length ? { kitText: say('fixFields') } : error
        )
        focusFirstError()
      }
    } finally {
      busy.current = false
      setSaving(false)
    }
  }

  /** What somebody else changed, and which of it this person changed too. */
  const clash = (mine, theirs, current) => {
    const old = start(mine)
    const now = start(theirs)
    const moved = controls.filter(
      ({ field }) => !kit.sameInput(field, old[field.id], now[field.id])
    )
    const touched = editable.filter(
      ({ field }) => !kit.sameInput(field, old[field.id], current[field.id])
    )
    const both = moved.filter(
      (control) =>
        touched.includes(control) &&
        !kit.sameInput(
          control.field,
          current[control.field.id],
          now[control.field.id]
        )
    )
    return {
      row: theirs,
      both,
      others: moved.filter((control) => !both.includes(control)),
      touched: touched.map(({ field }) => field.id),
      // Their value stands unless this person says otherwise.
      picks: Object.fromEntries(both.map(({ field }) => [field.id, 'theirs'])),
    }
  }
  const settle = () => {
    const now = start(conflict.row)
    const keep = conflict.touched.filter(
      (id) => (conflict.picks[id] || 'mine') === 'mine'
    )
    const merged = { ...now }
    keep.forEach((id) => (merged[id] = values[id]))
    setBase(conflict.row)
    setValues(merged)
    return save(conflict.row, merged, keep)
  }
  const drop = () => {
    setBase(conflict.row)
    setValues(start(conflict.row))
    setConflict(null)
    setFailure(null)
  }

  if (conflict) {
    return h(ConflictPanel, {
      conflict,
      values,
      saving,
      failure,
      onPick: (id, side) =>
        setConflict((old) => ({ ...old, picks: { ...old.picks, [id]: side } })),
      onSave: settle,
      onDrop: drop,
    })
  }

  // Not a <form>: the page's frame is sealed without `allow-forms`, so a browser
  // never fires `submit` in it. Enter in a one-line field saves instead.
  const onKeyDown = (event) => {
    const { target } = event
    const oneLine = target.tagName === 'INPUT' && target.type !== 'checkbox'
    if (event.key !== 'Enter' || !oneLine || event.defaultPrevented) return
    if (event.isComposing || !allowed) return
    event.preventDefault()
    save(base, values)
  }

  return h(
    'div',
    {
      ref: form,
      class: 'jd-form',
      role: 'form',
      'aria-label': submitLabel || say(base ? 'save' : 'add'),
      'aria-busy': saving ? 'true' : undefined,
      onKeyDown,
    },
    !allowed && h(Notice, null, say('viewOnlyRights')),
    failure && h(Notice, { tone: 'danger' }, kit.explain(failure)),
    h(
      'div',
      { class: 'jd-form__fields' },
      controls.map((control) => {
        const { field, label, hint, required, fixed } = control
        const id = `${prefix}-${field.id}`
        if (fixed || !allowed) {
          return h(
            'div',
            { key: field.id, class: cx('jd-field', control.full && 'is-full') },
            h('span', { class: 'jd-field__label' }, label),
            h(
              'div',
              { class: 'jd-field__fixed' },
              h(Value, {
                field,
                value: base ? kit.cell(base, field) : defaults[field.name],
              })
            )
          )
        }
        return h(
          FieldRow,
          {
            key: field.id,
            id,
            label,
            hint,
            required,
            error: errors[field.id],
            full:
              control.full ??
              ['long_text', 'multiple_select'].includes(field.type),
          },
          (describedBy) =>
            h(FieldInput, {
              id,
              field,
              describedBy,
              config: control,
              value: values[field.id],
              invalid: Boolean(errors[field.id]),
              disabled: saving,
              onChange: (value) => set(field, value),
            })
        )
      })
    ),
    h(
      'div',
      { class: 'jd-form__actions' },
      allowed &&
        h(
          Button,
          { kind: 'primary', busy: saving, onClick: () => save(base, values) },
          saving ? say('saving') : submitLabel || say('save')
        ),
      onCancel && h(Button, { onClick: () => onCancel() }, say('cancel'))
    )
  )
}

const ConflictPanel = ({
  conflict,
  values,
  saving,
  failure,
  onPick,
  onSave,
  onDrop,
}) => {
  const id = kit.useId()
  const title = useRef(null)
  useEffect(() => title.current.focus(), [])
  return h(
    'div',
    { class: 'jd-conflict', role: 'group', 'aria-labelledby': id },
    h('h3', { id, ref: title, tabIndex: -1 }, say('conflictTitle')),
    h('p', null, say(conflict.both.length ? 'conflictPick' : 'conflictNone')),
    failure && h(Notice, { tone: 'danger' }, kit.explain(failure)),
    conflict.both.map(({ field, label }) =>
      h(
        'fieldset',
        { key: field.id },
        h('legend', null, label),
        ['theirs', 'mine'].map((side) =>
          h(
            'label',
            {
              key: side,
              class: cx(
                'jd-pick',
                conflict.picks[field.id] === side && 'is-on'
              ),
            },
            h('input', {
              type: 'radio',
              name: `${id}-${field.id}`,
              checked: conflict.picks[field.id] === side,
              onChange: () => onPick(field.id, side),
            }),
            h(
              'span',
              { class: 'jd-muted' },
              say(side === 'mine' ? 'conflictMine' : 'conflictTheirs')
            ),
            h(Value, {
              field,
              value:
                side === 'mine'
                  ? shown(field, values[field.id])
                  : kit.cell(conflict.row, field),
            })
          )
        )
      )
    ),
    conflict.others.length > 0 &&
      h(
        'p',
        { class: 'jd-muted' },
        say('conflictOther', {
          names: conflict.others
            .map(({ label }) => label)
            .join(kit.tr('، ', ', ')),
        })
      ),
    h(
      'div',
      { class: 'jd-form__actions' },
      h(
        Button,
        { kind: 'primary', busy: saving, onClick: () => onSave() },
        say('conflictSave')
      ),
      h(Button, { disabled: saving, onClick: onDrop }, say('conflictDrop'))
    )
  )
}
/** A form value back in the shape `Value` shows. */
const shown = (field, input) =>
  field.type === 'single_select'
    ? (field.options || []).find((option) => String(option.id) === input) ||
      null
    : input

/** A row as a list of labels and values. */
const Details = ({ table, row, fields }) =>
  h(
    'dl',
    { class: 'jd-details' },
    kit.resolveFields(table, fields || table.fields).map((config) => {
      const { field, label } = config
      const value = kit.cell(row, field)
      return h(
        'div',
        { key: field.id, class: config.full ? 'is-full' : '' },
        h('dt', null, label),
        h(
          'dd',
          null,
          config.render ? config.render(value, row) : h(Value, { field, value })
        )
      )
    })
  )

Object.assign(kit.ui, { Form, Details })
