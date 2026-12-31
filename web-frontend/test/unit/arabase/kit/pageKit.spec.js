import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { getPageKitScript } from '@jadawel/modules/arabase/views/utils/pageKit'
import textsSource from '@jadawel/modules/arabase/views/kit/texts.js?raw'
import { createMockJadawel } from './mockJadawel'

// The test build leaves style sheets empty.
vi.mock('@jadawel/modules/arabase/views/kit/kit.css?raw', () => ({
  default: ':root { --jd-brand: #17191c; }',
}))
vi.mock('@jadawel/modules/arabase/views/kit/sage.css?raw', () => ({
  default: ':root { --jd-brand: #278053; }',
}))

const STATUS = [
  { id: 1, value: 'Sent', color: 'light-blue' },
  { id: 2, value: 'Paid', color: 'green' },
]
const makeTables = () => [
  {
    key: 'customers',
    fields: [
      { id: 10, name: 'Name', type: 'text' },
      { id: 11, name: 'Email', type: 'email' },
    ],
    rows: [
      { values: { Name: 'Noura', Email: 'n@example.com' } },
      { values: { Name: 'Khalid', Email: '' } },
    ],
  },
  {
    key: 'invoices',
    fields: [
      { id: 20, name: 'Number', type: 'text' },
      { id: 21, name: 'Customer', type: 'link_row', linkTable: 'customers' },
      { id: 22, name: 'Amount', type: 'number', decimals: 2 },
      { id: 23, name: 'Status', type: 'single_select', options: STATUS },
      { id: 24, name: 'Issued', type: 'date' },
      { id: 25, name: 'Total', type: 'formula', readOnly: true },
    ],
    rows: Array.from({ length: 25 }, (_, i) => ({
      values: {
        Number: `INV-${String(i + 1).padStart(3, '0')}`,
        Customer: [(i % 2) + 1],
        Amount: String((i + 1) * 0.1),
        Status: (i % 2) + 1,
        Issued: '2026-03-05',
        Total: 'x',
      },
    })),
  },
]

let mock, ui, h, root
const sleep = (time) => new Promise((done) => setTimeout(done, time))
/** Lets the kit draw, and on a busy machine waits until it has loaded. */
const tick = async (time = 20) => {
  await sleep(time)
  const loading = '.jd-skeleton, .jd-spinner, [aria-busy=true]'
  for (let i = 0; i < 100 && root.querySelector(loading); i++) await sleep(20)
  await sleep(0)
}

const start = (options = {}) => {
  mock = createMockJadawel({ tables: makeTables(), ...options })
  window.jadawel = mock
  new Function(getPageKitScript())()
  ui = mock.ui
  h = ui.h
}
const show = async (vnode) => {
  ui.render(vnode, root)
  await tick()
}
const $ = (selector) => root.querySelector(selector)
const $$ = (selector) => [...root.querySelectorAll(selector)]
const text = () => root.textContent
const button = (label) =>
  $$('button').find((item) => item.textContent.trim() === label)
const control = (label) => {
  const found = $$('label').find((item) => item.textContent.startsWith(label))
  return document.getElementById(found.htmlFor)
}
const type = async (label, value) => {
  const input = control(label)
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await tick(5)
}
const click = async (element, time) => {
  element.click()
  await tick(time)
}
const calls = (action, key) =>
  mock.mock.calls.filter(
    (call) => call.action === action && (!key || call.key === key)
  )

beforeEach(() => {
  root = document.createElement('div')
  document.body.appendChild(root)
  start()
})
afterEach(() => {
  root.remove()
  delete window.jadawel
})

describe('the kit script', () => {
  test('a page made with the first look keeps it, and any other is black and white', () => {
    const mono = getPageKitScript()
    const sage = getPageKitScript('sage')

    expect(getPageKitScript('mono')).toBe(mono)
    expect(getPageKitScript('constructor')).toBe(mono)
    expect(mono).not.toContain('--jd-brand:#278053')
    // The last rule wins, so the first look comes after the kit's own.
    expect(sage.lastIndexOf('--jd-brand:#278053')).toBeGreaterThan(
      sage.indexOf('--jd-brand:#17191c')
    )
    expect(sage.length).toBeLessThan(120000)
  })

  test('can sit in an inline script and needs neither network nor storage', () => {
    const script = getPageKitScript()
    expect(script).not.toMatch(/<\/script/i)
    expect(script).not.toMatch(
      /\bfetch\(|XMLHttpRequest|localStorage|sessionStorage|\beval\(/
    )
    expect(script).toContain('Copyright (c) 2015-present Jason Miller')
    // It travels with every page that uses it.
    expect(script.length).toBeLessThan(120000)
  })

  test('has every text in both languages, with the same placeholders', () => {
    const kit = {}
    new Function('kit', textsSource)(kit)
    const { ar, en } = kit.texts
    expect(Object.keys(ar)).toEqual(Object.keys(en))
    const holes = (value) => (value.match(/\{\w+\}/g) || []).sort()
    Object.keys(en).forEach((key) => {
      expect(holes(ar[key])).toEqual(holes(en[key]))
      expect(ar[key]).not.toMatch(/[٠-٩]/)
    })
    expect(ar.months.split(' ')).toHaveLength(12)
  })

  test('formats with Western digits in both languages', () => {
    expect(ui.fmt.money('1250.5')).toBe('SAR 1,250.50')
    expect(ui.fmt.money(null)).toBe('')
    expect(ui.fmt.date('2026-01-31')).toBe('31/01/2026')
    expect(ui.fmt.compact(51400)).toBe('51.4K')
    mock.mock.setApp({ locale: 'ar' })
    expect(ui.fmt.money('1250.5')).toBe('1,250.50 ر.س')
    expect(ui.fmt.month('2026-03')).toBe('مارس 2026')
    expect(ui.tr('نعم', 'Yes')).toBe('نعم')
  })

  test('sums money without drifting, and never calls a hidden field zero', () => {
    const rows = [{ values: { A: '0.1' } }, { values: { A: '0.2' } }]
    expect(ui.sum(rows, 'A')).toBe(0.3)
    expect(ui.sum(rows, 'Hidden')).toBeNull()
    expect(ui.sum([], 'A')).toBe(0)
  })
})

describe('Table', () => {
  const table = (props) =>
    h(ui.Table, {
      table: mock.table('invoices'),
      columns: ['Number', 'Customer', 'Amount', 'Status'],
      ...props,
    })

  test('shows rows by type, pages on the server and states the true count', async () => {
    await show(table())
    expect($$('tbody tr')).toHaveLength(20)
    expect($('tbody tr').textContent).toBe('INV-001Noura0.10Sent')
    expect(text()).toContain('of 25')
    await click(button('Next'))
    await vi.waitFor(() => expect($$('tbody tr')).toHaveLength(5))
    expect(calls('list').at(-1)).toMatchObject({ page: 2, size: 20 })
  })

  test('sorts by a column and searches after typing stops', async () => {
    await show(table())
    await click(button('Amount'))
    await click(button('Amount'))
    expect($$('th')[2].getAttribute('aria-sort')).toBe('descending')
    expect($('tbody tr').textContent).toContain('INV-025')
    const search = $('input[type=search]')
    search.value = 'INV-003'
    search.dispatchEvent(new Event('input', { bubbles: true }))
    await tick(400)
    expect($$('tbody tr')).toHaveLength(1)
    search.value = 'nothing like it'
    search.dispatchEvent(new Event('input', { bubbles: true }))
    await tick(400)
    expect(text()).toContain('No matches')
  })

  test('filters by a choice, together with the fixed part of the query', async () => {
    await show(
      table({
        filters: ['Status'],
        where: [{ field: 'Customer', op: 'link_row_has', value: '2' }],
      })
    )
    await click(button('Paid'))
    expect(calls('list').at(-1).filters).toEqual([
      { field: 'Customer', op: 'link_row_has', value: 2 },
      { field: 'Status', op: 'equal', value: 2 },
    ])
    expect(text()).toContain('of 12')
  })

  test('opens a row from its first cell, for a keyboard as well', async () => {
    const opened = []
    await show(table({ onRowClick: (row) => opened.push(row.id) }))
    await click($('.jd-open'))
    await click($$('tbody tr')[1].querySelectorAll('td')[2])
    expect(opened).toEqual([1, 2])
  })

  test('leaves out a field this person may not see', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    await show(table({ columns: ['Number', 'Secret'] }))
    expect($$('thead th')).toHaveLength(1)
    expect(warn).toHaveBeenCalled()
    warn.mockRestore()
  })

  test('says what failed and tries again', async () => {
    mock.mock.failNext('list', 'rate_limited')
    await show(table())
    expect($('[role=alert]').textContent).toContain('Message for rate_limited.')
    await click(button('Try again'))
    expect($$('tbody tr')).toHaveLength(20)
  })

  test('loads again after a save elsewhere', async () => {
    await show(table())
    mock.mock.editElsewhere('invoices', 1, { Number: 'CHANGED' })
    mock.mock.refresh()
    await tick()
    expect($('tbody tr').textContent).toContain('CHANGED')
  })
})

describe('Form', () => {
  const form = (props) =>
    h(ui.Form, { table: mock.table('invoices'), ...props })

  test('adds a row once however often Save is pressed', async () => {
    const saved = []
    await show(
      form({
        fields: ['Number', 'Amount', 'Status', 'Customer'],
        values: { Status: 'Sent', Customer: [{ id: 2, value: 'Khalid' }] },
        onSaved: (row) => saved.push(row),
      })
    )
    await type('Number', 'INV-900')
    await type('Amount', '١٬٢٥٠٫٥')
    button('Save').click()
    button('Save').click()
    await tick()
    expect(calls('create')).toHaveLength(1)
    expect(calls('create')[0].values).toEqual({
      field_20: 'INV-900',
      field_22: '1250.5',
      field_23: 1,
      field_21: [2],
    })
    expect(saved[0].values.Status.value).toBe('Sent')
  })

  test('is not a <form>: the sealed frame never lets one submit', async () => {
    await show(form({ fields: ['Number'] }))
    expect($('form')).toBeNull()
    await type('Number', 'INV-901')
    control('Number').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })
    )
    await tick()
    expect(calls('create')).toHaveLength(1)
  })

  test('edits only what changed, with the version that was read', async () => {
    const row = await mock.table('invoices').get(3)
    await show(form({ row, fields: ['Number', 'Amount'] }))
    // The same number written another way is not a change.
    await type('Amount', '0.300')
    await type('Number', 'INV-X')
    await click(button('Save'))
    expect(calls('update')[0]).toMatchObject({
      id: 3,
      version: row.version,
      values: { field_20: 'INV-X' },
    })
  })

  test('puts problems at their field and keeps what was typed', async () => {
    await show(
      form({
        fields: [{ field: 'Number', required: true }, 'Amount'],
        validate: ({ Amount }) => Amount > 5 && { Amount: 'Too much' },
      })
    )
    await type('Amount', 'abc')
    await click(button('Save'))
    expect($$('.jd-field__error').map((item) => item.textContent)).toEqual([
      'This field is required.',
      'Enter a number, such as 1250.50.',
    ])
    expect(control('Number').getAttribute('aria-invalid')).toBe('true')
    await type('Number', 'N')
    await type('Amount', '9')
    await click(button('Save'))
    expect($('.jd-field__error').textContent).toBe('Too much')
    await type('Amount', '4')
    mock.mock.failNext('create', 'invalid', { fields: { Number: ['Taken'] } })
    await click(button('Save'))
    expect($('.jd-field__error').textContent).toBe('Taken')
    expect(control('Number').value).toBe('N')
  })

  test('repeats a save whose answer was lost with the same request', async () => {
    await show(form({ fields: ['Number'] }))
    await type('Number', 'INV-902')
    mock.mock.failNext('create', 'offline', { afterSaving: true })
    await click(button('Save'))
    expect(control('Number').value).toBe('INV-902')
    await click(button('Save'))
    const [first, second] = calls('create')
    expect(second.requestId).toBe(first.requestId)
    expect(mock.mock.rows('invoices')).toHaveLength(26)
  })

  test('on a conflict writes only what the person chose', async () => {
    const row = await mock.table('invoices').get(1)
    await show(form({ row, fields: ['Number', 'Amount', 'Status'] }))
    await type('Number', 'MINE')
    await type('Amount', '7')
    mock.mock.editElsewhere('invoices', 1, { Number: 'THEIRS', Status: 2 })
    await click(button('Save'))
    expect(text()).toContain('Someone else changed this row')
    expect(text()).toContain('THEIRS')
    expect(text()).toContain('Also changed: Status.')
    await click(button('Save my choices'))
    // Their number stands, this person's amount is kept, the status is left be.
    expect(calls('update')[1].values).toEqual({ field_22: '7' })
    expect(mock.mock.rows('invoices')[0].cells).toMatchObject({
      Number: 'THEIRS',
      Amount: '7',
      Status: 2,
    })
  })

  test('shows values without inputs when this person may not save', async () => {
    mock.mock.setApp({ canSave: false, reason: 'not_allowed' })
    const row = await mock.table('invoices').get(1)
    await show(form({ row, fields: ['Number'] }))
    expect($('input')).toBeNull()
    expect(button('Save')).toBeUndefined()
    expect(text()).toContain('INV-001')
  })

  test('finds and picks a linked row with the keyboard', async () => {
    await show(
      form({ fields: [{ field: 'Customer', single: true }, 'Number'] })
    )
    const input = control('Customer')
    input.focus()
    await type('Customer', 'kha')
    await tick(320)
    expect($$('[role=option]')).toHaveLength(1)
    input.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'Enter',
        bubbles: true,
        cancelable: true,
      })
    )
    await tick()
    expect($('.jd-link__chosen').textContent).toContain('Khalid')
    expect(calls('create')).toHaveLength(0)
  })
})

describe('AppShell', () => {
  const screens = [
    {
      key: 'home',
      title: 'Home',
      view: () => h(ui.Screen, { title: 'Start' }),
    },
    {
      key: 'list',
      title: 'Invoices',
      view: ({ params }) => {
        const table = ui.useTable('invoices')
        const { row } = ui.useRow(table, params.id || 1)
        return h(ui.Screen, { title: row ? row.values.Number : '…' })
      },
    },
  ]
  const app = { screens: screens.map(({ key, title }) => ({ key, title })) }

  test('moves between screens and follows Back', async () => {
    start({ app })
    await show(h(ui.AppShell, { title: 'App', screens }))
    expect($('h1').textContent).toBe('Start')
    ui.go('list', { id: 4 })
    await tick()
    expect($('h1').textContent).toBe('INV-004')
    expect($('[aria-current=page]').textContent).toBe('Invoices')
    mock.mock.back()
    await tick()
    expect($('h1').textContent).toBe('Start')
  })

  test('says why nothing can be read, and starts once approved', async () => {
    start({
      app: {
        ...app,
        canSave: false,
        reason: 'not_approved',
        reasonText: 'Waiting for approval.',
      },
      route: { screen: 'list', params: {} },
    })
    await show(h(ui.AppShell, { title: 'App', screens }))
    expect(text()).toContain('Waiting for approval.')
    mock.mock.setApp({ canSave: true, reason: null, reasonText: null })
    await tick(40)
    expect($('h1').textContent).toBe('INV-001')
  })

  test.each(['offline', 'off', 'stale'])(
    'gives the reason when the runtime names nobody (%s)',
    async (reason) => {
      start({
        app: {
          ...app,
          canSave: false,
          user: null,
          reason,
          reasonText: 'Load the page again.',
        },
        route: { screen: 'list', params: {} },
      })
      await show(h(ui.AppShell, { title: 'App', screens }))
      expect(text()).toContain('Load the page again.')
      expect(text()).not.toContain('Sign in')
    }
  )

  test('a visitor on a public link is asked to sign in', async () => {
    start({
      app: {
        ...app,
        canSave: false,
        reason: 'public',
        user: null,
        screens: [],
      },
      route: { screen: 'list', params: {} },
    })
    await show(h(ui.AppShell, { title: 'App', screens }))
    expect(text()).toContain('Sign in to Jadawel to open this app.')
  })

  test('one broken screen does not blank the app', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    const Broken = () => {
      throw new Error('oops')
    }
    start({ app })
    await show(
      h(ui.AppShell, {
        title: 'App',
        screens: [{ key: 'home', title: 'Home', view: Broken }, screens[1]],
      })
    )
    expect(text()).toContain('oops')
    ui.go('list')
    await tick()
    expect($('h1').textContent).toBe('INV-001')
    error.mockRestore()
  })
})

describe('Chart', () => {
  const data = [
    { label: 'Jan', value: 10 },
    { label: 'Feb', value: 30 },
  ]

  test.each(['bar', 'line', 'donut'])('%s names its values', async (type) => {
    await show(h(ui.Chart, { type, data, label: 'Sales' }))
    expect($('[role=img]').getAttribute('aria-label')).toContain('Feb: 30')
    await click(button('Show as table'))
    expect($$('.jd-chart tbody tr')).toHaveLength(2)
  })

  test('says when there is nothing to draw', async () => {
    await show(h(ui.Chart, { data: [] }))
    expect(text()).toContain('No data to show')
  })
})

const guide = resolve(
  process.cwd(),
  '../backend/src/arabase/mcp/page/kit_guide.py'
)
describe.skipIf(!existsSync(guide))('the guide for assistants', () => {
  test('has an example that runs, on every screen', async () => {
    const script = readFileSync(guide, 'utf8').match(
      /<script>([\s\S]*?)<\/script>/
    )[1]
    const status = [
      { id: 1, value: 'Open' },
      { id: 2, value: 'Done' },
    ]
    start({
      app: {
        screens: [
          { key: 'home', title: 'Tasks' },
          { key: 'task', title: 'Task' },
        ],
      },
      tables: [
        {
          key: 'projects',
          fields: [{ id: 1, name: 'Name', type: 'text' }],
          rows: [{ values: { Name: 'Move' } }],
        },
        {
          key: 'tasks',
          fields: [
            { id: 2, name: 'Title', type: 'text' },
            { id: 3, name: 'Project', type: 'link_row', linkTable: 'projects' },
            { id: 4, name: 'Due', type: 'date' },
            { id: 5, name: 'Status', type: 'single_select', options: status },
            { id: 6, name: 'Hours', type: 'number' },
          ],
          rows: [
            { values: { Title: 'Pack', Project: [1], Status: 1, Hours: '3' } },
          ],
        },
      ],
    })
    root.innerHTML = '<div id="app"></div>'
    new Function('jadawel', script)(mock)
    await tick(40)
    const figures = $$('.jd-stat__value').map((item) => item.textContent)
    expect(figures).toEqual(['1', '3'])
    await click(button('New task'))
    expect(control('Status').value).toBe('1')
    await type('Title', 'Clean')
    await click(button('Save'), 40)
    expect($('dialog')).toBeNull()
    expect($$('tbody tr')).toHaveLength(2)
    const pack = $$('.jd-open').find((item) => item.textContent === 'Pack')
    await click(pack, 40)
    expect($('h1').textContent).toBe('Pack')
    await click(button('Edit'))
    expect(control('Title').value).toBe('Pack')
  })
})

// The first app is served by the backend; it is checked here because it is made
// of this kit. Not there when only the frontend is checked out.
const starter = resolve(
  process.cwd(),
  '../backend/src/arabase/page_starter/customers_invoices'
)
describe.skipIf(!existsSync(`${starter}.html`))('the first app', () => {
  test.each(['ar', 'en'])('opens every screen in %s', async (locale) => {
    const html = readFileSync(`${starter}.html`, 'utf8')
    const { languages } = JSON.parse(readFileSync(`${starter}.json`, 'utf8'))
    const { names, screens } = languages[locale]
    const { customer: C, invoice: I, status: S } = names
    const status = Object.values(S).map((value, i) => ({ id: i + 1, value }))
    start({
      app: {
        locale,
        screens: Object.entries(screens).map(([key, title]) => ({
          key,
          title,
        })),
      },
      tables: [
        {
          key: 'customers',
          fields: Object.values(C).map((name, i) => ({
            id: i + 1,
            name,
            type: 'text',
          })),
          rows: [{ values: { [C.name]: 'Noura' } }],
        },
        {
          key: 'invoices',
          fields: [
            { id: 11, name: I.number, type: 'text' },
            {
              id: 12,
              name: I.customer,
              type: 'link_row',
              linkTable: 'customers',
            },
            { id: 13, name: I.issued, type: 'date' },
            { id: 14, name: I.due, type: 'date' },
            { id: 15, name: I.amount, type: 'number', decimals: 2 },
            { id: 16, name: I.status, type: 'single_select', options: status },
            { id: 17, name: I.notes, type: 'long_text' },
          ],
          rows: [
            {
              values: {
                [I.number]: 'INV-0007',
                [I.customer]: [1],
                [I.issued]: '2020-01-01',
                [I.due]: '2020-02-01',
                [I.amount]: '500',
                [I.status]: 2,
              },
            },
          ],
        },
      ],
    })
    const warn = vi.spyOn(console, 'warn')
    root.innerHTML =
      '<div id="app"></div><script type="application/json" id="names"></script>'
    root.querySelector('#names').textContent = JSON.stringify(names)
    const script = html.match(/<script>([\s\S]*?)<\/script>/)[1]
    new Function('jadawel', script)(mock)
    await tick(40)

    const money = locale === 'ar' ? '500.00 ر.س' : 'SAR 500.00'
    expect($('h1').textContent).toBe(screens.home)
    expect($$('.jd-stat__value')[1].textContent).toBe(money)
    for (const [screen, params, expected] of [
      ['customers', {}, 'Noura'],
      ['customer', { id: 1 }, 'INV-0007'],
      ['invoices', {}, 'INV-0007'],
      ['invoices', { show: 'overdue' }, 'INV-0007'],
    ]) {
      ui.go(screen, params)
      await tick(40)
      expect($('.jd-shell__page').textContent).toContain(expected)
      expect($('.jd-crash')).toBeNull()
    }
    expect(warn).not.toHaveBeenCalled()
    warn.mockRestore()
  })
})
