/* global kit */
// What every special piece stands on: saving at once with a way back, and
// small helpers for a first screen that speaks in one sentence.

const { preact, hooks, cx } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { tr, fmt } = kit

const calm = () =>
  Boolean(
    window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )

// ---- a way back ------------------------------------------------------------

const UNDO_TIME = 8000
let last = null
let undoTimer = 0
const showUndo = (next) => {
  clearTimeout(undoTimer)
  last = next
  kit.emit('undo')
  if (next) undoTimer = setTimeout(() => showUndo(null), UNDO_TIME)
}

/**
 * `undoable(text, run, back)`: runs, says what it did and offers the way back.
 * Resolves to what `run` gave. A failure is said, and nothing is offered.
 */
const undoable = async (text, run, back) => {
  try {
    const result = await run()
    showUndo({ id: Date.now() + Math.random(), text, back })
    return result
  } catch (error) {
    kit.toast(kit.explain(error), { tone: 'danger' })
    return undefined
  }
}

const UndoBar = () => {
  kit.useSignal('undo')
  const takeBack = async () => {
    const { back } = last
    showUndo(null)
    try {
      await back()
    } catch (error) {
      kit.toast(kit.explain(error), { tone: 'danger' })
    }
  }
  return h(
    'div',
    { class: 'jd-undo', role: 'status' },
    last &&
      h(
        'p',
        { key: last.id },
        h('span', null, last.text),
        last.back &&
          h(
            'button',
            { type: 'button', onClick: takeBack },
            tr('تراجع', 'Undo')
          )
      )
  )
}

// ---- rows that change under the finger -------------------------------------

/** A value as it is written, in the shape a row shows it. */
const shown = (field, value, rows) => {
  if (value === null || value === undefined || !field) return value ?? null
  if (typeof value === 'object' && !Array.isArray(value)) return value
  const option = (one) =>
    (field.options || []).find((item) => item.id === one || item.value === one)
  if (field.type === 'single_select') return option(value) || null
  if (field.type === 'multiple_select') return value.map(option).filter(Boolean)
  if (field.type === 'link_row') {
    const known = rows.flatMap((row) => row.values[field.name] || [])
    return value.map(
      (id) => known.find((item) => item.id === id) || { id, value: '' }
    )
  }
  return field.type === 'number' ? String(value) : value
}
/** A shown value in the simple form it is written in. */
const written = (value) => {
  if (Array.isArray(value)) return value.map((item) => item.id ?? item)
  return value && typeof value === 'object' ? value.id : (value ?? null)
}

/**
 * Every row of a table, for a screen that is changed by touching it:
 * `{ rows, loading, error, reload, complete, change, add }`.
 *
 * `change(row, values, text)` shows the change at once, saves it and offers undo.
 * `row` may be a list, and `values` a function of the row. When the save fails
 * the old value comes back and the person is told.
 * `add(values, text, takeBack)` adds a row; there is no deleting, so undo writes
 * `takeBack` to it, such as `{ Status: 'Cancelled' }`. Without it there is no undo.
 */
const useBoard = (table, query = {}) => {
  const state = kit.useRows(table, { all: true, ...query })
  const [drafts, setDrafts] = useState({})
  const pending = useRef({})
  const newest = useRef({})
  // Undo may run long after the drawing it was made in.
  const latest = useRef([])
  latest.current = state.rows

  const rows = state.rows.map((row) =>
    drafts[row.id]
      ? { ...row, values: { ...row.values, ...drafts[row.id] } }
      : row
  )
  useEffect(() => {
    // The server's answer is here: only what is still on its way stays drawn.
    // A row that left the list, such as a paid invoice, is still known from its
    // own save: undo needs its latest version.
    state.rows.forEach((row) => delete newest.current[row.id])
    setDrafts((old) =>
      Object.fromEntries(
        Object.entries(old).filter(([id]) => pending.current[id])
      )
    )
  }, [state.rows])

  const draw = (id, values) => {
    const view = {}
    Object.entries(values).forEach(([name, value]) => {
      view[name] = shown(kit.fieldOf(table, name), value, latest.current)
    })
    setDrafts((old) => ({ ...old, [id]: { ...old[id], ...view } }))
  }
  // Saves of one row wait for each other, or the second would look like
  // somebody else's change.
  const save = async (row, values) => {
    const { id } = row
    draw(id, values)
    const before = pending.current[id] || Promise.resolve()
    const mine = before
      .catch(() => {})
      .then(async () => {
        const known = latest.current.find((item) => item.id === id) || row
        newest.current[id] = await table.update(
          newest.current[id] || known,
          values
        )
      })
    pending.current[id] = mine
    try {
      await mine
    } catch (error) {
      setDrafts(({ [id]: gone, ...rest }) => rest)
      if (error?.code === 'conflict') state.reload()
      throw error
    } finally {
      if (pending.current[id] === mine) delete pending.current[id]
    }
  }

  const change = (target, values, text) => {
    const list = Array.isArray(target) ? target : [target]
    const steps = list.map((row) => {
      const next = typeof values === 'function' ? values(row) : values
      const old = {}
      Object.keys(next).forEach(
        (name) => (old[name] = written(row.values[name]))
      )
      return { row, next, old }
    })
    const all = (key) =>
      Promise.all(steps.map((step) => save(step.row, step[key])))
    return undoable(
      text,
      () => all('next'),
      () => all('old')
    )
  }
  const add = (values, text, takeBack) => {
    let made = null
    return undoable(
      text,
      async () => (made = await table.create(values)),
      takeBack && (() => table.update(made, takeBack))
    )
  }
  return { ...state, rows, change, add }
}

// ---- movement --------------------------------------------------------------

/**
 * A ref for a list whose children carry `data-k`: things that change place slide
 * there, so the eye can follow them.
 */
const useSlide = () => {
  const old = useRef(null)
  return useRef((element) => {
    if (!element) return
    const now = {}
    element.querySelectorAll('[data-k]').forEach((item) => {
      const key = item.dataset.k
      const place = { x: item.offsetLeft, y: item.offsetTop }
      now[key] = place
      if (!old.current || calm() || !item.animate) return
      const was = old.current[key]
      if (!was) {
        item.animate(
          [
            { opacity: 0, scale: 0.92 },
            { opacity: 1, scale: 1 },
          ],
          { duration: 240, easing: 'ease-out' }
        )
      } else if (was.x !== place.x || was.y !== place.y) {
        item.animate(
          [
            { translate: `${was.x - place.x}px ${was.y - place.y}px` },
            { translate: '0 0' },
          ],
          { duration: 380, easing: 'cubic-bezier(.2,.8,.2,1)' }
        )
      }
    })
    old.current = now
  }).current
}
/** Runs the slide after every drawing of the list in `box`. */
const useSliding = () => {
  const box = useRef(null)
  const slide = useSlide()
  useEffect(() => slide(box.current))
  return box
}

/** A number that runs to its new value: `h(Count, { value, format })`. */
const Count = ({ value, format = fmt.number }) => {
  const [view, setView] = useState(value)
  const at = useRef(value)
  useEffect(() => {
    if (calm() || at.current === value || !window.requestAnimationFrame) {
      at.current = value
      setView(value)
      return undefined
    }
    const from = at.current
    const start = performance.now()
    let frame = 0
    const step = () => {
      const part = Math.min(1, (performance.now() - start) / 500)
      at.current =
        part < 1 ? from + (value - from) * (1 - (1 - part) ** 3) : value
      setView(at.current)
      if (part < 1) frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [value])
  // While it runs it has no decimals; the last value is the exact one.
  return h('bdi', null, format(view === value ? value : Math.round(view)))
}

/** The time of day in hours (13.5), current while the screen is open. */
const useNow = () => {
  const read = () => {
    const date = new Date()
    return date.getHours() + date.getMinutes() / 60
  }
  const [now, setNow] = useState(read)
  useEffect(() => {
    const timer = setInterval(() => setNow(read()), 30000)
    return () => clearInterval(timer)
  }, [])
  return now
}

// ---- words -----------------------------------------------------------------

/**
 * A number with its noun, right in both languages:
 * `plural(3, ['موعد', 'موعدان', 'مواعيد', 'موعد'], ['visit', 'visits'])`.
 * The Arabic forms are for 1, for 2, for 3 to 10, and for the rest.
 */
const plural = (count, [one, two, few, many], [single, several]) => {
  const number = fmt.number(count)
  const rest = Math.abs(count) % 100
  if (!tr(true, false)) {
    return `${number} ${Math.abs(count) === 1 ? single : several}`
  }
  if (count === 1) return one
  if (count === 2) return two
  return `${number} ${rest >= 3 && rest <= 10 ? few : many}`
}

/** One choice of a few, always visible: `{ label, options, value, onChange }`. */
const Pills = ({ label, options, value, onChange, small }) =>
  h(
    'div',
    {
      class: cx('jd-pills', small && 'is-small'),
      role: 'group',
      'aria-label': label,
    },
    options.map((option) => {
      const one = typeof option === 'object' ? option : { value: option }
      return h(
        'button',
        {
          type: 'button',
          key: one.value,
          'aria-pressed': String(one.value === value),
          onClick: () => onChange(one.value),
        },
        one.label ?? one.value
      )
    })
  )

/**
 * The one next thing to do, under the main piece: a sentence, a quiet rest of it
 * and at most two buttons. Give it a `key` so a new step fades in.
 */
const NextStep = ({ title, text, children }) =>
  h(
    'div',
    { class: 'jd-next' },
    h('p', null, title && h('b', null, title), title && text ? ' ' : '', text),
    children
  )

/**
 * One line and its button, for a name in the next step. Not a <form>: in the
 * page's sealed frame a browser never fires `submit`, so Enter is read here.
 */
const QuickAdd = ({ label, button, onSave }) => {
  const [text, setText] = useState('')
  const save = () => {
    if (!text.trim()) return
    setText('')
    onSave(text.trim())
  }
  return h(
    Fragment,
    null,
    h('input', {
      class: 'jd-input',
      'aria-label': label,
      placeholder: label,
      autocomplete: 'off',
      value: text,
      onInput: (event) => setText(event.target.value),
      onKeyDown: (event) => {
        if (event.key === 'Enter' && !event.isComposing) save()
      },
    }),
    h(kit.ui.Button, { kind: 'primary', onClick: save }, button)
  )
}

Object.assign(kit, { calm, useSliding, UndoBar })
Object.assign(kit.ui, {
  undoable,
  useBoard,
  useNow,
  Count,
  plural,
  Pills,
  NextStep,
  QuickAdd,
})

/**
 * Put a text where the person can paste it, for example a message they send from
 * their own phone. The frame may not use the newer clipboard. True when it worked.
 */
kit.ui.copyText = (text) => {
  const box = document.createElement('textarea')
  box.value = text
  box.setAttribute('readonly', '')
  box.style.cssText = 'position:fixed;opacity:0'
  // Inside an open dialog nothing outside of it can be selected.
  const home = document.querySelector('dialog[open]') || document.body
  const before = document.activeElement
  home.appendChild(box)
  box.select()
  let done
  try {
    done = document.execCommand('copy')
  } catch {
    done = false
  }
  box.remove()
  if (before && before.focus) before.focus({ preventScroll: true })
  return done
}
