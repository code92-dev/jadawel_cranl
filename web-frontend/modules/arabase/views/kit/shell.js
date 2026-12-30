/* global kit */
// The app frame with its screens, and `render`, which starts everything.

const { preact, hooks, say, cx, jadawel } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { Icon, IconButton, Notice, Loading, Boundary, Toaster } = kit

/**
 * `{ title, screens, theme }`. A screen is `{ key, title, icon, view }`, where
 * `view` is a component that receives `{ params }`. The first screen is where the
 * app starts; `nav: false` keeps a screen out of the menu and `parent` names the
 * menu entry it belongs to. `theme` is auto (default), light or dark.
 */
const AppShell = ({ title, screens, theme = 'auto', children }) => {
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
    document.title = [current.title, name].filter(Boolean).join(' · ')
    // A new screen starts at its top, and a screen reader starts reading there.
    if (started.current && content.current) {
      content.current.scrollTop = 0
      const heading = content.current.querySelector('h1')
      if (heading) heading.focus({ preventScroll: true })
    }
    started.current = true
  }, [address])

  return h(
    'div',
    { class: 'jd-shell' },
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
    h(
      'aside',
      { class: 'jd-shell__side' },
      h('p', { class: 'jd-shell__name' }, name),
      menu.length > 1 &&
        h(
          'nav',
          { 'aria-label': say('navigation') },
          menu.map((item) =>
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
        ),
      app.user && h('p', { class: 'jd-shell__user' }, app.user.name)
    ),
    h(
      'main',
      { ref: content, class: 'jd-shell__main', tabIndex: -1 },
      h(
        'div',
        { class: 'jd-shell__page' },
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
