/* global kit */
// The small pieces: icon, button, badge, value, card, figures, dialog, toast.

const { preact, hooks, say, cx } = kit
const { h, Fragment, createContext, Component } = preact
const { useState, useEffect, useRef, useContext } = hooks

// 24px stroke icons. `back` and `next` point along the reading direction and
// are mirrored by CSS in right-to-left pages.
const ICONS = {
  home: 'M4 11l8-7 8 7v9h-5v-6H9v6H4z',
  users:
    'M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6M16 4.5a3.5 3.5 0 010 6.5M18 14.5c2.2.9 3.5 2.9 3.5 5.5',
  receipt: 'M6 3h12v18l-3-2-3 2-3-2-3 2zM9.5 8h5M9.5 12h5',
  table: 'M4 5h16v14H4zM4 10h16M4 14.5h16M10 10v9',
  chart: 'M5 20V11M12 20V4M19 20v-6',
  calendar: 'M4 6h16v14H4zM4 10.5h16M8 3.5V8M16 3.5V8',
  box: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  close: 'M6 6l12 12M18 6L6 18',
  plus: 'M12 5v14M5 12h14',
  search: 'M10.5 17a6.5 6.5 0 100-13 6.5 6.5 0 000 13zM15.5 15.5L20 20',
  filter: 'M4 6h16M7 12h10M10 18h4',
  edit: 'M4 20h4L19 9l-4-4L4 16zM13 7l4 4',
  alert: 'M12 4l9 16H3zM12 10v4.5M12 17.2v.1',
  lock: 'M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 017 0v3',
  phone:
    'M5 4h4l1.5 4.5-2 1.5a12 12 0 005.5 5.5l1.5-2L20 15v4a1.5 1.5 0 01-1.6 1.5C10.5 20 4 13.5 3.5 5.6A1.5 1.5 0 015 4z',
  mail: 'M3.5 6h17v12h-17zM4 6.5l8 6.5 8-6.5',
  settings: 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5',
  menu: 'M4 7h16M4 12h16M4 17h16',
  up: 'M6 14.5l6-6 6 6',
  down: 'M6 9.5l6 6 6-6',
  back: 'M14.5 6l-6 6 6 6',
  next: 'M9.5 6l6 6-6 6',
}
const Icon = ({ name, size = 20 }) =>
  h(
    'svg',
    {
      class: cx('jd-icon', `jd-icon--${name}`),
      width: size,
      height: size,
      viewBox: '0 0 24 24',
      'aria-hidden': 'true',
      focusable: 'false',
    },
    h('path', { d: ICONS[name] || ICONS.box })
  )

/**
 * `kind`: primary, secondary (default), ghost, danger. While a promise returned
 * by `onClick` is pending, the button is busy and further clicks do nothing.
 */
const Button = ({
  kind = 'secondary',
  icon,
  busy,
  small,
  onClick,
  disabled,
  children,
  class: extra,
  ...rest
}) => {
  const [working, setWorking] = useState(false)
  const running = useRef(false)
  const isBusy = busy || working
  const click = async (event) => {
    if (running.current || busy || !onClick) return
    const result = onClick(event)
    if (!result || typeof result.then !== 'function') return
    running.current = true
    setWorking(true)
    try {
      await result
    } catch (error) {
      toast(kit.explain(error), { tone: 'danger' })
    } finally {
      running.current = false
      setWorking(false)
    }
  }
  return h(
    'button',
    {
      type: 'button',
      ...rest,
      disabled,
      'aria-busy': isBusy ? 'true' : undefined,
      class: cx('jd-button', `jd-button--${kind}`, small && 'is-small', extra),
      onClick: click,
    },
    isBusy
      ? h('span', { class: 'jd-spinner', 'aria-hidden': 'true' })
      : icon && h(Icon, { name: icon, size: 18 }),
    children && h('span', null, children)
  )
}

const IconButton = ({ icon, label, ...rest }) =>
  h(
    'button',
    {
      type: 'button',
      class: 'jd-icon-button',
      'aria-label': label,
      title: label,
      ...rest,
    },
    h(Icon, { name: icon })
  )

// Option colours arrive as names such as `light-blue`; only the hue counts.
const HUES = 'blue green cyan orange yellow red brown purple pink gray'.split(
  ' '
)
const hueOf = (color) =>
  HUES.find((hue) => String(color || '').endsWith(hue)) || 'gray'

/** A status pill: `{ option }` from a choice field, or `{ color }` with text. */
const Badge = ({ option, color, children }) =>
  h(
    'span',
    { class: `jd-badge jd-hue-${hueOf(color || (option && option.color))}` },
    children || (option && option.value)
  )

const LTR_TYPES = ['email', 'url', 'phone_number']

/** A cell value shown the way its field type deserves. */
const Value = ({ field, value }) => {
  if (
    value === null ||
    value === undefined ||
    value === '' ||
    value.length === 0
  )
    return h('span', { class: 'jd-muted', 'aria-label': say('none') }, '—')
  if (field.type === 'boolean') {
    return value
      ? h(
          'span',
          { class: 'jd-yes' },
          h(Icon, { name: 'check', size: 18 }),
          say('yes')
        )
      : h('span', { class: 'jd-muted' }, say('no'))
  }
  if (field.type === 'single_select' && value.value !== undefined) {
    return h(Badge, { option: value })
  }
  if (field.type === 'multiple_select' && Array.isArray(value)) {
    return h(
      'span',
      { class: 'jd-badges' },
      value.map((option) => h(Badge, { key: option.id, option }))
    )
  }
  return h(
    'bdi',
    { dir: LTR_TYPES.includes(field.type) ? 'ltr' : undefined },
    kit.toText(value, field)
  )
}

/** A panel with an optional title and actions. */
const Card = ({ title, actions, children, flush }) => {
  const id = kit.useId()
  return h(
    'section',
    {
      class: cx('jd-card', flush && 'is-flush'),
      'aria-labelledby': title && id,
    },
    (title || actions) &&
      h(
        'header',
        { class: 'jd-card__head' },
        h('h2', { id }, title),
        actions && h('div', { class: 'jd-row' }, actions)
      ),
    children
  )
}

/** Children side by side where they fit, stacked on a phone. */
const Grid = ({ min = 280, children }) =>
  h('div', { class: 'jd-grid', style: { '--jd-min': `${min}px` } }, children)

/**
 * One figure: `{ label, value, hint, tone, loading, error, onClick }`. `tone` is
 * good, warning or danger and marks the figure without recolouring it.
 */
const StatCard = ({ label, value, hint, tone, loading, error, onClick }) => {
  const missing = value === undefined || value === null || value === ''
  const body = [
    h('span', { class: 'jd-stat__label' }, label),
    h(
      'strong',
      { class: 'jd-stat__value' },
      error
        ? '—'
        : loading && missing
          ? h('span', { class: 'jd-skeleton', 'aria-label': say('loading') })
          : missing
            ? '—'
            : value
    ),
    (hint || error) &&
      h(
        'span',
        { class: 'jd-stat__hint' },
        error ? kit.explain(error, true) : hint
      ),
  ]
  const name = cx('jd-stat', tone && `jd-stat--${tone}`)
  return onClick
    ? h('button', { type: 'button', class: name, onClick }, body)
    : h('div', { class: name }, body)
}
/** Holds StatCards as one ruled strip. */
const Stats = ({ children }) => h('div', { class: 'jd-stats' }, children)

const EmptyState = ({ title, text, icon = 'table', action, children }) =>
  h(
    'div',
    { class: 'jd-empty' },
    h('span', { class: 'jd-empty__mark' }, h(Icon, { name: icon, size: 24 })),
    h('p', { class: 'jd-empty__title' }, title || say('noData')),
    text && h('p', { class: 'jd-muted' }, text),
    action || children
  )

/** A message inside the page. `tone`: info (default), warning, danger, good. */
const Notice = ({ tone = 'info', title, action, children }) =>
  h(
    'div',
    {
      class: `jd-notice jd-notice--${tone}`,
      role: tone === 'danger' ? 'alert' : 'status',
    },
    h(Icon, {
      name: tone === 'good' ? 'check' : tone === 'info' ? 'lock' : 'alert',
    }),
    h(
      'div',
      null,
      title && h('strong', null, title),
      children && h('div', null, children)
    ),
    action
  )

const ErrorNotice = ({ error, onRetry }) =>
  h(
    Notice,
    {
      tone: 'danger',
      action:
        onRetry &&
        h(Button, { small: true, onClick: () => onRetry() }, say('retry')),
    },
    kit.explain(error, true)
  )

const Loading = ({ rows = 4 }) =>
  h(
    'div',
    { class: 'jd-loading', role: 'status', 'aria-label': say('loading') },
    Array.from({ length: rows }, (_, i) =>
      h('span', {
        key: i,
        class: 'jd-skeleton',
        style: { width: `${92 - ((i * 17) % 45)}%` },
      })
    )
  )

// ---- dialog ----------------------------------------------------------------

const DialogContext = createContext(null)

/**
 * Render it to open it, stop rendering it to close it. `onClose` runs on Escape,
 * the close button and a press outside. A Form inside with unsaved changes makes
 * the dialog ask first.
 */
const Dialog = ({ title, onClose, children, footer, wide, open = true }) =>
  open ? h(DialogBox, { title, onClose, footer, wide }, children) : null

const DialogBox = ({ title, onClose, children, footer, wide }) => {
  const box = useRef(null)
  const id = kit.useId()
  const dirty = useRef(false)
  const [asking, setAsking] = useState(false)
  const control = useRef({
    /** Start in the first field, also when the form arrives a little later. */
    focusFirst: () => {
      const element = box.current
      const field = element.querySelector(
        '.jd-dialog__body :is(input, select, textarea):not([disabled])'
      )
      // On a phone, focusing a field would throw the keyboard over the form.
      const phone =
        window.matchMedia && window.matchMedia('(max-width: 640px)').matches
      const idle = document.activeElement === element.querySelector('h2')
      if (field && idle && !phone) field.focus()
    },
    setDirty: (value) => {
      dirty.current = value
      if (!value) setAsking(false)
    },
  }).current
  useEffect(() => {
    if (asking) box.current.querySelector('.jd-dialog__ask .is-keep').focus()
  }, [asking])
  const close = () => {
    if (dirty.current) setAsking(true)
    else if (onClose) onClose()
  }
  useEffect(() => {
    const element = box.current
    const before = document.activeElement
    if (element.showModal) element.showModal()
    else element.setAttribute('open', '')
    element.querySelector('h2').focus()
    control.focusFirst()
    return () => {
      if (element.close && element.open) element.close()
      if (before && before.isConnected && before.focus) before.focus()
    }
  }, [])
  return h(
    'dialog',
    {
      ref: box,
      class: cx('jd-dialog', wide && 'is-wide'),
      'aria-labelledby': id,
      onCancel: (event) => {
        event.preventDefault()
        close()
      },
      onMouseDown: (event) => event.target === box.current && close(),
    },
    h(
      'div',
      { class: 'jd-dialog__box' },
      h(
        'header',
        { class: 'jd-dialog__head' },
        h('h2', { id, tabIndex: -1 }, title),
        h(IconButton, { icon: 'close', label: say('close'), onClick: close })
      ),
      asking &&
        h(
          'div',
          {
            class: 'jd-dialog__ask',
            role: 'alertdialog',
            'aria-label': say('discardTitle'),
          },
          h('span', null, say('discardTitle')),
          h(
            Button,
            {
              small: true,
              kind: 'danger',
              onClick: () => onClose && onClose(),
            },
            say('discard')
          ),
          h(
            Button,
            { small: true, class: 'is-keep', onClick: () => setAsking(false) },
            say('keepEditing')
          )
        ),
      h(
        'div',
        { class: 'jd-dialog__body' },
        h(DialogContext.Provider, { value: control }, children)
      ),
      footer && h('footer', { class: 'jd-dialog__foot' }, footer)
    )
  )
}

// ---- toast -----------------------------------------------------------------

let toasts = []
const dropToast = (id) => {
  toasts = toasts.filter((item) => item.id !== id)
  kit.emit('toast')
}
/** A short message that leaves by itself; a danger message stays until closed. */
const toast = (text, { tone = 'good', time = 5000 } = {}) => {
  const id = Date.now() + Math.random()
  toasts = [...toasts.slice(-2), { id, text, tone }]
  kit.emit('toast')
  if (tone !== 'danger') setTimeout(() => dropToast(id), time)
  return () => dropToast(id)
}
/** The same as a component: shows its text for as long as it is rendered. */
const Toast = ({ tone, children }) => {
  useEffect(
    () => toast(children, { tone, time: 1e9 }),
    [String(children), tone]
  )
  return null
}

const Toaster = () => {
  kit.useSignal('toast')
  const box = useRef(null)
  useEffect(() => {
    // The browser's top layer, so a message is not hidden behind a dialog.
    const element = box.current
    if (!element.showPopover) return
    if (element.matches(':popover-open')) element.hidePopover()
    if (toasts.length) element.showPopover()
  })
  return h(
    'div',
    {
      ref: box,
      class: 'jd-toasts',
      popover: 'manual',
      role: 'status',
      'aria-live': 'polite',
    },
    toasts.map((item) =>
      h(
        'div',
        { key: item.id, class: `jd-toast jd-toast--${item.tone}` },
        h(Icon, { name: item.tone === 'good' ? 'check' : 'alert', size: 18 }),
        h('span', null, item.text),
        h(IconButton, {
          icon: 'close',
          label: say('close'),
          onClick: () => dropToast(item.id),
        })
      )
    )
  )
}

/** Keeps one broken screen from blanking the whole app. */
class Boundary extends Component {
  componentDidCatch(error) {
    // Missing rights are an answer, not a fault.
    if (window.console && !error.kitText) console.error(error)
    this.setState({ error })
    // Rights may have come since: try the screen again.
    this.stop = kit.on('app', () => this.setState({ error: null }))
  }

  componentDidUpdate() {
    if (!this.state.error && this.stop) this.stop()
  }

  componentWillUnmount() {
    if (this.stop) this.stop()
  }

  render({ children }, { error }) {
    if (!error) return children
    const known = error.kitText || error.code
    return h(
      'div',
      { class: 'jd-crash' },
      h(
        Notice,
        { tone: known ? 'info' : 'danger', title: known ? '' : say('crashed') },
        known ? kit.explain(error, true) : String(error.message || error)
      )
    )
  }
}

const useDialog = () => useContext(DialogContext)

Object.assign(kit, {
  Icon,
  Button,
  IconButton,
  Badge,
  Value,
  Card,
  Notice,
  ErrorNotice,
  Loading,
  EmptyState,
  Toaster,
  Boundary,
  toast,
  useDialog,
  hueOf,
})
Object.assign(kit.ui, {
  Icon,
  Button,
  IconButton,
  Badge,
  Value,
  Card,
  Grid,
  Stats,
  StatCard,
  EmptyState,
  Notice,
  ErrorNotice,
  Loading,
  Dialog,
  Toast,
  toast,
})
