/* global kit */
// The app frame with its screens, and `render`, which starts everything.

const { preact, hooks, say, cx, jadawel } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { Icon, IconButton, Notice, Loading, Boundary, Toaster } = kit

// Named in colors.css. Another name leaves the default.
const COLORS = ['ocean', 'teal', 'sky', 'cobalt', 'indigo', 'navy']

/**
 * `{ title, screens, theme }`. A screen is `{ key, title, icon, view }`, where
 * `view` is a component that receives `{ params }`. The first screen is where the
 * app starts; `nav: false` keeps a screen out of the menu and `parent` names the
 * menu entry it belongs to. `theme` is auto (default), light or dark.
 *
 * `simple` puts the name in one quiet line above and the other screens behind one
 * small button, for an app whose first screen is one main piece; `note` is a few
 * words at the end of that line. `color` is one of the kit's cold colours, `logo`
 * a `data:` picture and `accent` a logo's own colour for small touches.
 */
const AppShell = ({
  title,
  screens,
  theme = 'auto',
  simple,
  note,
  color,
  logo,
  accent,
  children,
}) => {
  const app = kit.useApp()
  const { screen, params } = kit.useRoute()
  const content = useRef(null)
  const started = useRef(false)
  const current = screens.find((item) => item.key === screen) || screens[0]
  const marked = current.nav === false ? current.parent : current.key
  const menu = screens.filter((item) => item.nav !== false)
  const address = `${current.key}?${JSON.stringify(params)}`
  const name = title || app.name || ''

  const dark = kit.useMedia('(prefers-color-scheme: dark)')
  useEffect(() => {
    kit.setTheme(theme === 'auto' ? dark : theme === 'dark')
  }, [theme, dark])
  useEffect(() => {
    const html = document.documentElement
    if (COLORS.includes(color)) html.dataset.jdColor = color
    else delete html.dataset.jdColor
    if (accent) html.style.setProperty('--jd-accent', accent)
    else html.style.removeProperty('--jd-accent')
  }, [color, accent])
  useEffect(() => {
    document.title = [current.title, name].filter(Boolean).join(' · ')
    // A new screen starts at its top, and a screen reader starts reading there.
    if (started.current && content.current) {
      content.current.scrollTop = 0
      const heading = content.current.querySelector('h1')
      if (heading) heading.focus({ preventScroll: true })
    }
    started.current = true
  }, [address])

  const mark = [
    logo && h('img', { key: 'logo', class: 'jd-logo', src: logo, alt: '' }),
    name,
  ]
  const entries = menu.map((item) =>
    h(
      'button',
      {
        key: item.key,
        type: 'button',
        'aria-current': item.key === marked ? 'page' : undefined,
        onClick: () => kit.go(item.key),
      },
      h(Icon, { name: item.icon || 'table' }),
      h('span', null, item.title)
    )
  )
  return h(
    'div',
    { class: cx('jd-shell', simple && 'is-simple', accent && 'has-accent') },
    h(
      'a',
      {
        class: 'jd-skip',
        href: '#',
        onClick: (event) => {
          event.preventDefault()
          content.current.focus()
        },
      },
      say('skip')
    ),
    !simple &&
      h(
        'aside',
        { class: 'jd-shell__side' },
        h('p', { class: 'jd-shell__name' }, mark),
        menu.length > 1 &&
          h('nav', { 'aria-label': say('navigation') }, entries),
        app.user && h('p', { class: 'jd-shell__user' }, app.user.name)
      ),
    h(
      'main',
      { ref: content, class: 'jd-shell__main', tabIndex: -1 },
      h(
        'div',
        { class: 'jd-shell__page' },
        simple &&
          h(
            'header',
            { class: 'jd-top' },
            h('p', { class: 'jd-top__name' }, mark),
            note && h('p', { class: 'jd-muted' }, note),
            menu.length > 1 && h(Menu, { key: address }, entries)
          ),
        // When nothing can be read either, the screen itself says why.
        app.canSave === false &&
          !kit.BLOCKING.includes(app.reason) &&
          h(Notice, null, app.reasonText || say('viewOnly')),
        h(
          Boundary,
          { key: address },
          current.view ? h(current.view, { params }) : children
        )
      )
    )
  )
}

/** The other screens behind one button. A new screen draws it anew, so closed. */
const Menu = ({ children }) => {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const close = (event) => {
      if (event.key === 'Escape') box.current.querySelector('button').focus()
      else if (event.key || box.current.contains(event.target)) return
      setOpen(false)
    }
    document.addEventListener('pointerdown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('pointerdown', close)
      document.removeEventListener('keydown', close)
    }
  }, [open])
  return h(
    'div',
    { class: 'jd-menu', ref: box },
    h(IconButton, {
      icon: 'menu',
      label: say('navigation'),
      'aria-expanded': String(open),
      onClick: () => setOpen(!open),
    }),
    open && h('nav', { 'aria-label': say('navigation') }, children)
  )
}

/** A screen's heading, back button and actions, above its content. */
const Screen = ({ title, subtitle, back, actions, children }) =>
  h(
    Fragment,
    null,
    h(
      'header',
      { class: 'jd-screen' },
      back &&
        h(IconButton, {
          icon: 'back',
          label: say('back'),
          onClick: typeof back === 'function' ? back : () => kit.go(back),
        }),
      h(
        'div',
        { class: 'jd-screen__text' },
        h('h1', { tabIndex: -1 }, title),
        subtitle && h('p', { class: 'jd-muted' }, subtitle)
      ),
      actions && h('div', { class: 'jd-row' }, actions)
    ),
    children
  )

const Root = ({ children }) => {
  const [state, setState] = useState({ ready: false })
  useEffect(() => {
    let done = false
    const begin = (error) => {
      if (done) return
      done = true
      setState({ ready: true, error })
    }
    Promise.resolve(jadawel.ready).then(
      () => begin(),
      (error) => begin(error)
    )
  }, [])
  const { dir, locale } = jadawel.app || {}
  useEffect(() => {
    const html = document.documentElement
    if (dir) html.dir = dir
    if (locale) html.lang = locale
  }, [dir, locale, state.ready])
  return h(
    'div',
    { class: cx('jd-root', !state.ready && 'is-starting') },
    !state.ready
      ? h(Loading, null)
      : state.error
        ? h(kit.ErrorNotice, { error: state.error })
        : h(Boundary, null, children),
    kit.UndoBar && h(kit.UndoBar, null),
    h(Toaster, null)
  )
}

/** Start the app: `render(h(App))`. Waits for the data channel by itself. */
const render = (vnode, target) => {
  const start = () => {
    if (!document.getElementById('jd-styles')) {
      kit.setTheme(
        window.matchMedia &&
          window.matchMedia('(prefers-color-scheme: dark)').matches
      )
      const style = document.createElement('style')
      style.id = 'jd-styles'
      style.textContent = kit.styles
      // First in the head, so the page's own rules win.
      document.head.prepend(style)
    }
    let root = target || document.getElementById('app')
    if (!root) {
      root = document.createElement('div')
      root.id = 'app'
      document.body.appendChild(root)
    }
    root.textContent = ''
    preact.render(h(Root, null, vnode), root)
  }
  if (document.body) start()
  else document.addEventListener('DOMContentLoaded', start)
}

Object.assign(kit.ui, { AppShell, Screen, render })
