import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import {
  getPageKitFonts,
  getPageKitScript,
} from '@jadawel/modules/arabase/views/utils/pageKit'
import { createMockJadawel } from './mockJadawel'
import { makeLookData, makeLookTables } from './lookData'

// The test build leaves style sheets empty.
vi.mock('@jadawel/modules/arabase/views/kit/kit.css?raw', () => ({
  default: '',
}))

let mock, ui, h, root, warnings
const sleep = (time) => new Promise((done) => setTimeout(done, time))
const tick = async (time = 20) => {
  await sleep(time)
  const loading = '.jd-skeleton, .jd-spinner, [aria-busy=true]'
  for (let i = 0; i < 100 && root.querySelector(loading); i++) await sleep(20)
  await sleep(10)
}
const start = (options) => {
  delete window.jadawel
  mock = createMockJadawel(options)
  window.jadawel = mock
  new Function(getPageKitScript())()
  ui = mock.ui
  h = ui.h
}
const $ = (selector) => root.querySelector(selector)
const $$ = (selector) => [...root.querySelectorAll(selector)]
const find = (selector, text) =>
  $$(selector).find((item) =>
    `${item.textContent} ${item.getAttribute('aria-label') || ''}`.includes(
      text
    )
  )
const click = async (element) => {
  element.click()
  await tick()
}
const undo = () => click($('.jd-undo button'))
const cells = (key, name) => mock.mock.rows(key).map((row) => row.cells[name])
const title = () => $('h1').textContent

beforeEach(() => {
  // A Sunday, a little after noon, in a month with room in it.
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2027-01-03T12:15') })
  warnings = []
  vi.spyOn(console, 'warn').mockImplementation((text) => warnings.push(text))
  vi.spyOn(console, 'error').mockImplementation((text) => warnings.push(text))
  root = document.createElement('div')
  document.body.appendChild(root)
})
afterEach(() => {
  ui.render(null, root)
  root.remove()
  delete window.jadawel
  vi.restoreAllMocks()
  vi.useRealTimers()
})

// The server's folder is not in every container that runs these tests.
const folder = resolve(process.cwd(), '../backend/src/arabase/mcp/page/looks')
const looks = existsSync(folder)
  ? JSON.parse(readFileSync(resolve(folder, 'looks.json'), 'utf8'))
  : {}
const open = async (name, locale = 'en', change = (rows) => rows) => {
  const look = looks[name]
  const data = makeLookData(locale === 'ar')
  start({
    app: {
      locale,
      dir: locale === 'ar' ? 'rtl' : 'ltr',
      screens: look.screens,
    },
    tables: makeLookTables(look, change(data[name]), data.names),
  })
  const script = readFileSync(resolve(folder, `${name}.html`), 'utf8').match(
    /<script>([\s\S]*?)<\/script>/
  )[1]
  root.innerHTML = '<div id="app"></div>'
  new Function('jadawel', script)(mock)
  await tick(40)
}
const none = (rows) =>
  Object.fromEntries(Object.keys(rows).map((key) => [key, []]))

describe.skipIf(!existsSync(folder))('the ready first screens', () => {
  const names = Object.keys(looks)

  test.each(
    names.flatMap((name) => [
      [name, 'ar'],
      [name, 'en'],
    ])
  )('%s runs in %s, with rows and without', async (name, locale) => {
    await open(name, locale)
    expect($('.jd-crash')).toBe(null)
    expect(title().length).toBeGreaterThan(5)
    expect(/[\u0600-\u06FF]/.test(title())).toBe(locale === 'ar')
    expect(root.textContent).not.toMatch(/undefined|NaN|\[object|null/)

    await click($('.jd-menu button'))
    await click($$('.jd-menu nav button')[1])
    expect($('.jd-crash')).toBe(null)
    expect($('table, .jd-table')).not.toBe(null)

    await open(name, locale, none)
    expect($('.jd-crash')).toBe(null)
    expect(root.textContent).not.toMatch(/undefined|NaN|\[object|null/)
    expect(warnings).toEqual([])
  })

  test('a person who may only read can change nothing', async () => {
    for (const name of names) {
      const before = looks[name].tables.map((table) => table.rights)
      looks[name].tables.forEach((table) => (table.rights = ['read']))
      await open(name)
      looks[name].tables.forEach((table, i) => (table.rights = before[i]))
      expect($('.jd-crash')).toBe(null)
      expect($('.jd-day__gap, .jd-next input')).toBe(null)
      for (const item of $$('button:not(:disabled)').slice(0, 40)) item.click()
      await tick()
      expect(
        mock.mock.calls.filter((call) => /create|update/.test(call.action))
      ).toEqual([])
    }
  })

  test('clinic: the next step, a move by keyboard, a new visit, undo', async () => {
    await open('clinic')
    expect(title()).toBe('Hind and Joud are with the doctors now')
    const states = cells('appointments', 'Status')
    await click(find('.jd-next button', 'Send in'))
    expect(cells('appointments', 'Status')).not.toEqual(states)
    expect(title()).toBe('3 doctors are busy now')
    await undo()
    expect(title()).toBe('Hind and Joud are with the doctors now')

    const starts = cells('appointments', 'Start')
    find('.jd-day__item button', 'Majed').dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'ArrowRight',
        shiftKey: true,
        bubbles: true,
      })
    )
    await tick()
    expect(cells('appointments', 'Start')[1]).toBe(
      new Date('2027-01-03T13:30').toISOString()
    )
    await undo()
    expect(cells('appointments', 'Start').map((at) => +new Date(at))).toEqual(
      starts.map((at) => +new Date(at))
    )

    await click($('.jd-day__gap button'))
    const input = $('.jd-next input')
    input.value = 'Suad'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await tick(5)
    // No form: the sealed frame of a page never fires `submit`.
    expect($('form')).toBe(null)
    await click($('.jd-next .jd-button'))
    expect(cells('appointments', 'Patient')).toContain('Suad')
    await undo()
    // No row is deleted: it is cancelled and leaves the board.
    expect(find('.jd-day__item', 'Suad')).toBe(undefined)
  })

  test('restaurant: one tap finishes a dish everywhere; undo after serving', async () => {
    await open('restaurant')
    await click(find('.jd-sums button', 'Lamb kabsa'))
    expect(cells('order_items', 'Done').filter(Boolean)).toHaveLength(5)
    await undo()
    expect(cells('order_items', 'Done').filter(Boolean)).toHaveLength(1)

    await click($('.jd-ready button'))
    expect($('.jd-ready button')).toBe(null)
    // The order left the list, and undo still finds its latest version.
    await undo()
    expect($('.jd-ready button').textContent).toContain('Table 1')
  })

  test('shop: the slider writes the order, a jar can be left out', async () => {
    await open('shop')
    expect($$('.jd-jar__order').map((item) => item.textContent)).toEqual([
      ...['+42', '+48', '+9', '+3', 'Enough', 'Enough'],
    ])
    await click($('.jd-jar'))
    await click($('.jd-order .jd-button'))
    expect(cells('products', 'On the way')).toEqual([
      '0',
      '48',
      '9',
      '3',
      '0',
      '0',
    ])
    await undo()
    expect(cells('products', 'On the way')).toEqual(Array(6).fill('0'))
  })

  test('building: send the right person, note a request', async () => {
    await open('building')
    await click(find('.jd-site__side button', 'Send Saad'))
    expect(title()).toBe('2 units are waiting for someone')
    await click(find('.jd-window', '103'))
    await click(find('.jd-site__side button', 'Plumbing'))
    expect($('.jd-site__side').textContent).toContain('Yasser is in unit 503')
    await undo()
    expect($('.jd-site__side').textContent).toContain('All fine')
  })

  test('invoices: the reminder writes itself; paid leaves and comes back', async () => {
    await open('invoices')
    await click($('.jd-owed__head'))
    expect($('blockquote').textContent).toBe(
      'Hello, invoice 101 for SAR 6,400 is 68 days late. Please transfer it within 3 days.'
    )
    await click(find('.jd-owed__body button', 'Paid'))
    await sleep(700)
    expect($('.jd-figure').textContent).toBe('SAR 62,600')
    await undo()
    await sleep(700)
    expect($('.jd-figure').textContent).toBe('SAR 69,000')
  })

  test('nursery: who took the child; one who arrives', async () => {
    await open('nursery')
    await click(find('.jd-group button', 'Sara'))
    await click(find('.jd-next button', 'Mother'))
    expect(title()).toBe('13 children still here')
    expect(find('.jd-group button', 'Sara').textContent).toContain('Mother')
    await click(find('.jd-pills button', 'Arriving'))
    await click(find('.jd-group button', 'Tala'))
    expect(find('.jd-group button', 'Tala').className).toContain('is-in')
    await undo()
    expect(find('.jd-group button', 'Tala').className).toContain('is-away')
  })

  test('bookings: the last day of a month leads to the next one', async () => {
    vi.setSystemTime(new Date('2026-12-31T12:15'))
    await open('bookings')
    expect(title()).toBe('No weekend is left in this month')
    await click(find('.jd-next button', 'Show the next month'))
    expect(title()).toContain('is free the weekend of')
    expect($('[data-day="2027-01-07"]')).not.toBe(null)
  })

  test('bookings: two taps are a stay, a clash offers another place', async () => {
    await open('bookings')
    // As from the keyboard: a click without a pointer.
    await click($('[data-day="2027-01-04"]'))
    await click($('[data-day="2027-01-06"]'))
    expect($('.jd-next').textContent).toContain(
      'SAR 1,650 3 nights, Monday 4 Jan to Wednesday 6 Jan'
    )
    await click($('[data-day="2027-01-11"]'))
    await click($('[data-day="2027-01-14"]'))
    expect($('.jd-next').textContent).toContain('Those nights are taken.')
    await click($('.jd-next button'))
    expect(title()).toContain('Palm chalet')
  })
})

describe('changing rows by touch', () => {
  const table = {
    key: 'jobs',
    fields: [
      { id: 1, name: 'Name', type: 'text' },
      {
        id: 2,
        name: 'State',
        type: 'single_select',
        options: [
          { id: 5, value: 'Open' },
          { id: 6, value: 'Closed' },
        ],
      },
    ],
    rows: [{ values: { Name: 'One', State: 5 } }],
  }
  const Board = () => {
    const board = ui.useBoard(ui.useTable('jobs'))
    return h(
      'div',
      null,
      board.rows.map((row) =>
        h(
          'button',
          {
            key: row.id,
            onClick: () => {
              board.change(row, { State: 'Closed' }, 'Closed it')
              board.change(row, { Name: 'Two' }, 'Renamed it')
            },
          },
          `${row.values.Name} ${row.values.State?.value}`
        )
      )
    )
  }
  const show = async (options) => {
    start({ tables: [table], ...options })
    ui.render(h(Board), root)
    await vi.waitFor(() => expect($('button')).not.toBe(null))
  }

  test('is drawn at once, and two saves of a row do not clash', async () => {
    await show({ delay: 60 })
    $('button').click()
    await sleep(15)
    expect($('button').textContent).toBe('Two Closed')
    await tick(250)
    expect(cells('jobs', 'Name')).toEqual(['Two'])
    expect(cells('jobs', 'State')).toEqual([6])
    expect($('.jd-toast')).toBe(null)
  })

  test('goes back when it could not be saved, and says why', async () => {
    await show()
    mock.mock.failNext('update', 'offline')
    mock.mock.failNext('update', 'offline')
    await click($('button'))
    expect($('button').textContent).toBe('One Open')
    expect($('.jd-undo button')).toBe(null)
    expect($('.jd-toast--danger')).not.toBe(null)
  })
})

describe('colours and fonts of an app', () => {
  const shell = async (props) => {
    const screens = [{ key: 'home', title: 'Home', view: () => 'Hello' }]
    ui.render(h(ui.AppShell, { title: 'App', screens, ...props }), root)
    // Long enough for the effects that follow the drawing.
    await tick(150)
    return document.documentElement
  }

  test('only a colour of the kit is taken, and leaving it out removes it', async () => {
    start({ app: { screens: [{ key: 'home', title: 'Home' }] } })
    expect((await shell({ color: 'teal' })).dataset.jdColor).toBe('teal')
    expect((await shell({ color: 'orange' })).dataset.jdColor).toBe(undefined)
    const html = await shell({ accent: '#d8432e' })
    expect(html.style.getPropertyValue('--jd-accent')).toBe('#d8432e')
    expect((await shell({})).style.getPropertyValue('--jd-accent')).toBe('')
  })

  test('the fonts travel with a new app, and never hold a page back', async () => {
    start({})
    expect(await getPageKitFonts('sage')).toBe('')
    const fetch = vi.fn().mockRejectedValue(new Error('offline'))
    vi.stubGlobal('fetch', fetch)
    expect(await getPageKitFonts('mono')).toBe('')
    fetch.mockResolvedValue({
      ok: true,
      blob: async () => new Blob(['x'], { type: 'font/woff2' }),
    })
    const script = await getPageKitFonts('mono')
    vi.unstubAllGlobals()
    expect(script.match(/@font-face/g)).toHaveLength(3)
    expect(script).toContain('url(data:font/woff2;base64,')
    // The page joins the two into one script.
    delete window.jadawel
    window.jadawel = createMockJadawel({})
    new Function(script + getPageKitScript('mono'))()
    expect(window.jadawel.ui.QuickAdd).toBeTypeOf('function')
  })
})

test('a number with its noun in both languages', () => {
  start({ app: { locale: 'ar' } })
  const visits = (count) =>
    ui.plural(count, ['موعد', 'موعدان', 'مواعيد', 'موعد'], ['visit', 'visits'])
  expect([1, 2, 3, 10, 11, 100, 103].map(visits)).toEqual([
    ...['موعد', 'موعدان', '3 مواعيد', '10 مواعيد', '11 موعد'],
    ...['100 موعد', '103 مواعيد'],
  ])
  expect(ui.fmt.day('2027-01-14', true)).toBe('الخميس 14 يناير')
  expect(ui.clock('13:30')).toBe('1:30 م')
  start({ app: { locale: 'en' } })
  expect([1, 2].map(visits)).toEqual(['1 visit', '2 visits'])
})
