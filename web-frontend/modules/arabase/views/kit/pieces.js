/* global kit */
// Seven main pieces for a first screen, each the thing one kind of work looks at
// all day. They only draw and tell: the page keeps the rows and saves them.
// States mean the same in all of them: `need` waits for the person, `now` is
// happening or chosen, the rest is quiet.

const { preact, hooks, cx } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { tr, fmt, Icon, Button, useSliding } = kit
const { Count, plural, useNow } = kit.ui

const pad = (number) => String(number).padStart(2, '0')
const DAY_WORDS = () => [
  ['يوم', 'يومين', 'أيام', 'يوم'],
  ['day', 'days'],
]
const days = (count) => plural(count, ...DAY_WORDS())

// ---- the day ---------------------------------------------------------------

/** `'13:30'`, or a date with a time, to hours: 13.5. */
const toHours = (value) => {
  const parts = kit.dateParts(value)
  const [hour, minute] = String((parts && parts.time) || value || '0:0').split(
    ':'
  )
  return Number(hour) + Number(minute || 0) / 60
}
const toTime = (hours) => {
  const minutes = Math.round(hours * 60)
  return `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`
}
/** A time of day as people say it: `clock('13:30')` → `1:30 م`. */
const clock = (value) => {
  const [hour, minute] = toTime(
    typeof value === 'number' ? value : toHours(value)
  ).split(':')
  const twelve = Number(hour) % 12 || 12
  return `${twelve}:${minute} ${hour < 12 ? tr('ص', 'AM') : tr('م', 'PM')}`
}

/**
 * People or rooms down the side, the hours along the top. Tap a gap to add there,
 * drag an entry to move it, tap it to choose it.
 *
 * `lanes`: `[{ id, name, note }]`; `items`: `[{ id, lane, start, minutes, title,
 * note, state, fixed }]` with `state` open (not confirmed), set (default), need,
 * now or done; `date` (today), `from`, `to` (hours), `step` (30), `selected`.
 * `onPick(item)`, `onAdd({ lane, start, at })`, `onMove(item, { lane, start, at })`:
 * `start` is `'13:30'` and `at` the same as a full date for a date-and-time field.
 */
const DayBoard = ({
  lanes,
  items,
  date = kit.today(),
  from = 8,
  to = 17,
  step = 30,
  selected,
  onPick,
  onAdd,
  onMove,
  label,
}) => {
  const clockNow = useNow()
  const board = useSliding()
  const scroller = useRef(null)
  const rows = useRef({})
  const dragged = useRef(false)
  const [drag, setDrag] = useState(null)

  const all = items.map((item) => ({
    ...item,
    begin: toHours(item.start),
    length: (item.minutes || step) / 60,
  }))
  const first = Math.floor(Math.min(from, ...all.map((item) => item.begin)))
  const end = Math.ceil(
    Math.max(to, ...all.map((item) => item.begin + item.length))
  )
  const perHour = 60 / step
  const slots = Math.round((end - first) * perHour)
  const isToday = date === kit.today()
  const past = isToday ? clockNow : date < kit.today() ? end : first
  const line =
    isToday && clockNow > first && clockNow < end
      ? (clockNow - first) / (end - first)
      : null

  useEffect(() => {
    // On a phone the day is wider than the screen: start at the present, or at
    // the first one still to come when the present is outside of these hours.
    const box = scroller.current
    if (!box || box.scrollWidth <= box.clientWidth) return
    const open = all.filter((item) => item.state !== 'done')
    const next = Math.min(...open.map((item) => item.begin))
    const start = line ?? (open.length ? (next - first) / (end - first) : 0)
    const place = Math.max(0, box.scrollWidth * start - box.clientWidth * 0.3)
    box.scrollLeft = kit.isRtl() ? -place : place
  }, [date, slots])

  const isFree = (lane, begin, length, but) =>
    begin >= past &&
    begin >= first &&
    begin + length <= end + 0.001 &&
    !all.some(
      (item) =>
        item.lane === lane &&
        item.id !== but &&
        begin < item.begin + item.length - 0.001 &&
        item.begin < begin + length - 0.001
    )
  const place = (lane, begin) => {
    const start = toTime(begin)
    return { lane, start, at: new Date(`${date}T${start}`).toISOString() }
  }
  const nameOf = (lane) => (lanes.find((one) => one.id === lane) || {}).name

  const move = (item, lane, begin) => {
    if (lane === item.lane && begin === item.begin) return
    if (isFree(lane, begin, item.length, item.id)) {
      onMove(item, place(lane, begin))
    }
  }
  const canMove = (item) =>
    onMove && !item.fixed && item.state !== 'done' && item.state !== 'now'

  const hold = (item) => (event) => {
    if (!canMove(item) || event.button) return
    const element = event.currentTarget
    const box = element.getBoundingClientRect()
    const { clientX: x0, clientY: y0, pointerId } = event
    const touch = event.pointerType === 'touch'
    // A finger that moves at once is scrolling; one that rests is holding.
    let armed = !touch
    let moving = false
    let target = null
    const timer = touch && setTimeout(() => lift(), 220)
    const lift = () => {
      armed = moving = true
      dragged.current = true
      setDrag({ id: item.id, x: 0, y: 0, target: null })
    }
    const follow = (now) => {
      const x = now.clientX - x0
      const y = now.clientY - y0
      const far = Math.hypot(x, y) > 7
      if (!armed && far) return stop(now)
      if (!moving) {
        if (!far || !armed) return undefined
        lift()
        if (element.setPointerCapture) element.setPointerCapture(pointerId)
      }
      target = null
      const lane = lanes.find(({ id }) => {
        const row = rows.current[id].getBoundingClientRect()
        return now.clientY >= row.top - 8 && now.clientY <= row.bottom + 8
      })
      if (lane) {
        const row = rows.current[lane.id].getBoundingClientRect()
        const part = kit.isRtl()
          ? row.right - (box.right + x)
          : box.left + x - row.left
        const begin = first + Math.round((part / row.width) * slots) / perHour
        if (isFree(lane.id, begin, item.length, item.id)) {
          target = { lane: lane.id, begin }
        }
      }
      setDrag({ id: item.id, x, y, target })
      return undefined
    }
    const keep = (touched) => armed && touched.preventDefault()
    const stop = (now) => {
      clearTimeout(timer)
      window.removeEventListener('pointermove', follow)
      window.removeEventListener('pointerup', stop)
      window.removeEventListener('pointercancel', stop)
      element.removeEventListener('touchmove', keep)
      setDrag(null)
      if (moving && now.type === 'pointerup' && target) {
        move(item, target.lane, target.begin)
      }
      // The click that ends a drag is not a choice.
      setTimeout(() => (dragged.current = false))
    }
    window.addEventListener('pointermove', follow)
    window.addEventListener('pointerup', stop)
    window.addEventListener('pointercancel', stop)
    element.addEventListener('touchmove', keep, { passive: false })
  }
  const nudge = (item) => (event) => {
    if (!event.shiftKey || !canMove(item)) return
    const along = kit.isRtl() ? -1 : 1
    const steps = { ArrowRight: along, ArrowLeft: -along }[event.key]
    const down = { ArrowDown: 1, ArrowUp: -1 }[event.key]
    if (!steps && !down) return
    event.preventDefault()
    const index = lanes.findIndex((lane) => lane.id === item.lane)
    const lane = lanes[index + (down || 0)]
    if (lane) move(item, lane.id, item.begin + (steps || 0) / perHour)
  }

  const column = (begin) => Math.round((begin - first) * perHour) + 1
  const drawLane = (lane) => {
    const mine = all
      .filter((item) => item.lane === lane.id)
      .sort((a, b) => a.begin - b.begin)
    // Two at the same time stand under each other.
    const tracks = []
    mine.forEach((item) => {
      const free = tracks.findIndex((until) => until <= item.begin + 0.001)
      item.track = free < 0 ? tracks.length : free
      tracks[item.track] = item.begin + item.length
    })
    const gaps = []
    for (let i = 0; onAdd && i < slots; i++) {
      const begin = first + i / perHour
      if (isFree(lane.id, begin, 1 / perHour)) gaps.push(begin)
    }
    const target = drag && drag.target
    const held = drag && all.find((item) => item.id === drag.id)
    return h(
      'div',
      { class: 'jd-day__lane', key: lane.id },
      h(
        'p',
        { class: 'jd-day__name' },
        h('b', null, lane.name),
        lane.note && h('span', null, lane.note)
      ),
      h(
        'ol',
        {
          'aria-label': lane.name,
          style: { '--slots': slots, '--tracks': tracks.length || 1 },
          ref: (element) => (rows.current[lane.id] = element),
        },
        gaps.map((begin) =>
          h(
            'li',
            {
              key: `gap${begin}`,
              class: 'jd-day__gap',
              style: { '--at': column(begin), '--long': 1 },
            },
            h(
              'button',
              {
                type: 'button',
                'aria-label': tr(
                  `إضافة ${clock(begin)}، ${lane.name}`,
                  `Add at ${clock(begin)}, ${lane.name}`
                ),
                onClick: () => onAdd(place(lane.id, begin)),
              },
              h(Icon, { name: 'plus', size: 16 })
            )
          )
        ),
        target &&
          target.lane === lane.id &&
          h(
            'li',
            {
              key: 'target',
              class: 'jd-day__target',
              'aria-hidden': 'true',
              style: {
                '--at': column(target.begin),
                '--long': Math.round(held.length * perHour),
              },
            },
            clock(target.begin)
          ),
        mine.map((item) => {
          const holding = drag && drag.id === item.id
          return h(
            'li',
            {
              key: item.id,
              'data-k': item.id,
              class: cx(
                'jd-day__item',
                `is-${item.state || 'set'}`,
                canMove(item) && 'can-move',
                item.length * perHour < 1.5 && 'is-short',
                holding && 'is-held'
              ),
              style: {
                '--at': column(item.begin),
                '--long': Math.max(1, Math.round(item.length * perHour)),
                '--track': item.track + 1,
                transform: holding
                  ? `translate(${drag.x}px, ${drag.y}px)`
                  : undefined,
              },
            },
            h(
              'button',
              {
                type: 'button',
                'aria-pressed': String(item.id === selected),
                'aria-label': [item.title, clock(item.begin), item.note]
                  .filter(Boolean)
                  .join(tr('، ', ', ')),
                'aria-keyshortcuts': canMove(item)
                  ? 'Shift+ArrowLeft Shift+ArrowRight Shift+ArrowUp Shift+ArrowDown'
                  : undefined,
                onPointerDown: hold(item),
                onContextMenu: (event) =>
                  dragged.current && event.preventDefault(),
                onKeyDown: nudge(item),
                onClick: () => !dragged.current && onPick && onPick(item),
              },
              h('b', null, item.title),
              item.note && h('span', null, item.note)
            )
          )
        })
      )
    )
  }

  const hours = []
  for (let hour = first; hour < end; hour++) hours.push(hour)
  return h(
    'section',
    {
      class: cx('jd-day', drag && 'is-dragging'),
      'aria-label': label || tr('مواعيد اليوم', "The day's schedule"),
    },
    h(
      'div',
      { class: 'jd-day__scroll', ref: scroller },
      h(
        'div',
        { class: 'jd-day__board', ref: board, style: { '--slots': slots } },
        h(
          'div',
          { class: 'jd-day__hours', 'aria-hidden': 'true' },
          hours.map((hour) => h('span', { key: hour }, hour % 12 || 12))
        ),
        lanes.map(drawLane),
        line !== null &&
          h('i', { class: 'jd-day__now', style: { '--part': line } })
      )
    )
  )
}

// ---- orders ----------------------------------------------------------------

/**
 * What to make now, summed over every order, and the orders as slips that move
 * to the ready line when all of theirs is done.
 *
 * `tickets`: `[{ id, title, minutes, late, items: [{ id, name, count, done }] }]`,
 * the longest waiting first. `onDone(name, entries)`: one dish is done in every
 * order, `entries` being `[{ ticket, item }]`; `onItem(ticket, item)` turns one
 * around; `onServe(ticket)` hands a ready one over.
 */
const TicketWall = ({
  tickets,
  onDone,
  onItem,
  onServe,
  readyTitle = tr('جاهزة للتقديم', 'Ready to serve'),
  serveLabel = tr('قدم', 'Serve'),
}) => {
  const [hot, setHot] = useState('')
  const wall = useSliding()
  const isReady = (ticket) => ticket.items.every((item) => item.done)
  const open = tickets.filter((ticket) => !isReady(ticket))
  const ready = tickets.filter(isReady)
  const sums = {}
  open.forEach((ticket) =>
    ticket.items.forEach((item) => {
      if (item.done) return
      const sum = (sums[item.name] = sums[item.name] || {
        count: 0,
        entries: [],
      })
      sum.count += kit.toNumber(item.count ?? 1)
      sum.entries.push({ ticket, item })
    })
  )
  const names = Object.keys(sums).sort((a, b) => sums[b].count - sums[a].count)
  const heat = (name) => ({
    onMouseEnter: () => setHot(name),
    onMouseLeave: () => setHot(''),
    onFocus: () => setHot(name),
    onBlur: () => setHot(''),
  })
  return h(
    Fragment,
    null,
    names.length > 0 &&
      h(
        'section',
        { class: 'jd-sums', 'aria-label': tr('المطلوب الآن', 'To make now') },
        names.map((name) =>
          h(
            'button',
            {
              type: 'button',
              key: name,
              disabled: !onDone,
              'aria-label': tr(
                `انتهى ${name}، ${sums[name].count}`,
                `${name} done, ${sums[name].count}`
              ),
              ...heat(name),
              onClick: () => {
                setHot('')
                onDone(name, sums[name].entries)
              },
            },
            h('b', null, fmt.number(sums[name].count)),
            h('span', null, name)
          )
        )
      ),
    h(
      'div',
      { class: cx('jd-wall', hot && 'has-hot'), ref: wall },
      h(
        'section',
        { class: 'jd-tickets', 'aria-label': tr('الطلبات', 'Orders') },
        open.map((ticket) =>
          h(
            'article',
            {
              key: ticket.id,
              'data-k': ticket.id,
              class: cx(
                'jd-ticket',
                ticket.late && 'is-late',
                ticket.items.some((item) => item.name === hot && !item.done) &&
                  'is-hot'
              ),
            },
            h(
              'header',
              null,
              h('h2', null, ticket.title),
              ticket.minutes !== undefined &&
                h(
                  'span',
                  null,
                  tr(`${ticket.minutes} د`, `${ticket.minutes} min`)
                )
            ),
            h(
              'ul',
              null,
              ticket.items.map((item) =>
                h(
                  'li',
                  { key: item.id },
                  h(
                    'button',
                    {
                      type: 'button',
                      disabled: !onItem,
                      'aria-pressed': String(Boolean(item.done)),
                      class: item.name === hot ? 'is-hot' : undefined,
                      onClick: () => onItem(ticket, item),
                    },
                    h('b', null, fmt.number(item.count ?? 1)),
                    h('span', null, item.name)
                  )
                )
              )
            )
          )
        )
      ),
      h(
        'section',
        { class: 'jd-ready', 'aria-label': readyTitle },
        h(
          'h2',
          null,
          ready.length ? readyTitle : tr('لا شيء جاهز بعد', 'Nothing ready yet')
        ),
        ready.map((ticket) =>
          h(
            'button',
            {
              type: 'button',
              key: ticket.id,
              'data-k': ticket.id,
              disabled: !onServe,
              onClick: () => onServe(ticket),
            },
            `${serveLabel} `,
            h('b', null, ticket.title)
          )
        )
      )
    )
  )
}

// ---- stock -----------------------------------------------------------------

/**
 * How long each thing on the shelf lasts, and one slider that writes the whole
 * order. `items`: `[{ id, name, left, perDay, onWay, price }]`. `cover` is the
 * number of days to start from. `onOrder(lines, total)` gets `[{ item, count }]`.
 * Tapping a jar leaves it out of the order. The page can only save, so the button
 * says so; `orderLabel` changes it.
 */
const StockShelf = ({
  items,
  cover = 14,
  most = 30,
  low = 4,
  currency,
  orderLabel = tr('سجل الطلب', 'Save the order'),
  onOrder,
}) => {
  const [goal, setGoal] = useState(cover)
  const [skipped, setSkipped] = useState({})
  const id = kit.useId()
  const list = items.map((item) => {
    const daily = Math.max(0, kit.toNumber(item.perDay))
    const left = Math.max(0, kit.toNumber(item.left))
    const way = Math.max(0, kit.toNumber(item.onWay))
    const count = skipped[item.id]
      ? 0
      : Math.max(0, Math.ceil(goal * daily - left - way))
    return {
      item,
      left,
      way,
      count,
      room: Math.max(most * daily, left + way, 1),
      lasts: daily ? Math.floor((left + way) / daily) : Infinity,
    }
  })
  const lines = list
    .filter((one) => one.count)
    .map(({ item, count }) => ({ item, count }))
  const total =
    Math.round(
      lines.reduce(
        (sum, { item, count }) => sum + count * kit.toNumber(item.price),
        0
      ) * 100
    ) / 100
  const height = (part, room) => ({
    blockSize: `${Math.min(100, (part / room) * 100)}%`,
  })
  const word = ({ item, count, way }) =>
    count
      ? h('bdi', { dir: 'ltr' }, `+${fmt.number(count)}`)
      : skipped[item.id]
        ? tr('لا تطلبه', 'Left out')
        : way
          ? tr('في الطريق', 'On its way')
          : tr('يكفي', 'Enough')
  const lasting = (lasts) =>
    lasts === Infinity
      ? tr('لا يتحرك', 'Not selling')
      : lasts < 1
        ? tr('نفد', 'Out')
        : lasts > 99
          ? tr('99 يوم وأكثر', '99+ days')
          : plural(
              lasts,
              ['يوم واحد', 'يومان', 'أيام', 'يوم'],
              ['day left', 'days left']
            )
  return h(
    Fragment,
    null,
    h(
      'section',
      { class: 'jd-shelf', 'aria-label': tr('الرف', 'The shelf') },
      list.map((one) =>
        h(
          'button',
          {
            type: 'button',
            key: one.item.id,
            class: cx(
              'jd-jar',
              one.lasts < low && 'is-low',
              skipped[one.item.id] && 'is-off'
            ),
            'aria-pressed': String(!skipped[one.item.id]),
            'aria-label': [
              one.item.name,
              lasting(one.lasts),
              one.count
                ? tr(`نطلب ${one.count}`, `order ${one.count}`)
                : tr('لا نطلب', 'no order'),
            ].join(tr('، ', ', ')),
            onClick: () =>
              setSkipped({ ...skipped, [one.item.id]: !skipped[one.item.id] }),
          },
          h('span', { class: 'jd-jar__order' }, word(one)),
          h(
            'span',
            { class: 'jd-jar__glass' },
            h('i', {
              class: 'is-new',
              style: height(one.left + one.way + one.count, one.room),
            }),
            h('i', {
              class: 'is-way',
              style: height(one.left + one.way, one.room),
            }),
            h('i', { class: 'is-left', style: height(one.left, one.room) })
          ),
          h('b', null, one.item.name),
          h('span', { class: 'jd-jar__days' }, lasting(one.lasts))
        )
      )
    ),
    h(
      'div',
      { class: 'jd-order' },
      h(
        'label',
        { for: id },
        h(
          'span',
          null,
          tr('اطلب ما يكفي ', 'Order enough for '),
          h('b', null, days(goal))
        ),
        h('input', {
          id,
          type: 'range',
          min: 1,
          max: most,
          value: goal,
          'aria-valuetext': days(goal),
          style: { '--part': `${((goal - 1) / (most - 1)) * 100}%` },
          onInput: (event) => setGoal(Number(event.target.value)),
        })
      ),
      onOrder &&
        h(
          Button,
          {
            kind: 'primary',
            disabled: !lines.length,
            onClick: () => onOrder(lines, total),
          },
          lines.length
            ? h(
                Fragment,
                null,
                orderLabel,
                total > 0 && tr('، ', ', '),
                total > 0 &&
                  h(Count, {
                    value: total,
                    format: (value) =>
                      fmt.money(value, currency, value % 1 ? 2 : 0),
                  })
              )
            : tr('لا تحتاج أن تطلب', 'Nothing to order')
        )
    )
  )
}

// ---- a building ------------------------------------------------------------

/**
 * The building from the street: a window for each unit, dark where it waits and
 * light blue where somebody is at work. `floors`: `[{ id, units: [{ id, label,
 * text, state, note }] }]`, the top floor first; `text` is written on the window
 * in place of the label. The children stand beside it and say what the chosen
 * unit needs.
 */
const BuildingFront = ({ floors, selected, onPick, label, children }) =>
  h(
    'div',
    { class: 'jd-site' },
    h(
      'section',
      {
        class: 'jd-front',
        'aria-label': label || tr('المبنى', 'The building'),
      },
      floors.map((floor, index) =>
        h(
          'div',
          {
            key: floor.id ?? index,
            class: 'jd-front__floor',
            style: {
              '--units': Math.max(...floors.map((f) => f.units.length)),
            },
          },
          floor.units.map((unit) =>
            h(
              'button',
              {
                type: 'button',
                key: unit.id,
                class: cx('jd-window', unit.state && `is-${unit.state}`),
                'aria-pressed': String(unit.id === selected),
                'aria-label': [
                  unit.label,
                  unit.text,
                  unit.note ||
                    (unit.state ? '' : tr('لا بلاغات', 'nothing reported')),
                ]
                  .filter(Boolean)
                  .join(tr('، ', ', ')),
                onClick: () => onPick(unit),
              },
              unit.text || unit.label
            )
          )
        )
      ),
      h('div', { class: 'jd-front__door', 'aria-hidden': 'true' }, h('i'))
    ),
    h(
      'section',
      { class: 'jd-site__side', key: selected, 'aria-live': 'polite' },
      children
    )
  )

// ---- money owed ------------------------------------------------------------

/**
 * Every amount as a block as wide as it is large, and the same amounts as a list
 * that opens in place. `items`: `[{ id, title, amount, note, level }]`, `level` 0
 * (in time), 1 or 2 (the most urgent). `children(item)` draws the open one.
 */
const AmountBar = ({
  items,
  selected,
  onPick,
  children,
  shown = 8,
  label,
  format = fmt.number,
}) => {
  const [every, setEvery] = useState(false)
  const list = useSliding()
  const listed =
    every || items.length <= shown + 1 ? items : items.slice(0, shown)
  const open = items.find((item) => item.id === selected)
  if (open && !listed.includes(open)) listed.push(open)
  // Very many blocks would be hairs: the small rest becomes one.
  const largest = [...items]
    .sort((a, b) => kit.toNumber(b.amount) - kit.toNumber(a.amount))
    .slice(0, 24)
  const blocks = items.filter((item) => largest.includes(item))
  const rest = items
    .filter((item) => !largest.includes(item))
    .reduce((sum, item) => sum + kit.toNumber(item.amount), 0)
  const pick = (item) => onPick(item.id === selected ? null : item)
  return h(
    Fragment,
    null,
    h(
      'div',
      {
        class: 'jd-amounts',
        role: 'group',
        'aria-label': label || tr('حسب المبلغ', 'By amount'),
      },
      blocks.map((item) =>
        h('button', {
          type: 'button',
          key: item.id,
          class: cx(`is-${item.level || 0}`, item.id === selected && 'is-on'),
          style: { flexGrow: Math.max(kit.toNumber(item.amount), 0) },
          title: item.title,
          'aria-label': `${item.title}${tr('، ', ', ')}${format(item.amount)}`,
          onClick: () => pick(item),
        })
      ),
      rest > 0 &&
        h('i', {
          title: tr('غيرها', 'Others'),
          style: { flexGrow: rest },
        })
    ),
    h(
      'ul',
      { class: 'jd-owed', ref: list },
      listed.map((item) =>
        h(
          'li',
          {
            key: item.id,
            'data-k': item.id,
            class: cx(`is-${item.level || 0}`, item.id === selected && 'is-on'),
          },
          h(
            'button',
            {
              type: 'button',
              class: 'jd-owed__head',
              'aria-expanded': String(item.id === selected),
              onClick: () => pick(item),
            },
            h('i'),
            h('b', null, item.title),
            h('span', null, item.note),
            h('strong', null, format(item.amount))
          ),
          item.id === selected &&
            children &&
            h('div', { class: 'jd-owed__body' }, children(item))
        )
      )
    ),
    listed.length < items.length &&
      h(
        Button,
        { kind: 'ghost', onClick: () => setEvery(true) },
        tr(`اعرض الكل، ${items.length}`, `Show all ${items.length}`)
      )
  )
}

// ---- who is here -----------------------------------------------------------

/**
 * Everybody as a circle in their group; one tap says they came. `groups`:
 * `[{ id, name, people: [{ id, name, state, note, disabled }] }]`, `state` in,
 * away (default) or gone. `onTap(person)`.
 */
const PeopleRings = ({ groups, selected, onTap }) =>
  h(
    'div',
    { class: 'jd-groups' },
    groups.map((group) =>
      h(
        'section',
        { class: 'jd-group', key: group.id ?? group.name },
        h(
          'h2',
          null,
          group.name,
          h(
            'span',
            null,
            tr(
              `${group.people.filter((one) => one.state === 'in').length} من ${group.people.length}`,
              `${group.people.filter((one) => one.state === 'in').length} of ${group.people.length}`
            )
          )
        ),
        h(
          'ul',
          null,
          group.people.map((one) =>
            h(
              'li',
              { key: one.id },
              h(
                'button',
                {
                  type: 'button',
                  class: cx(
                    `is-${one.state || 'away'}`,
                    one.id === selected && 'is-on'
                  ),
                  'aria-pressed': String(one.state === 'in'),
                  disabled: one.disabled || !onTap,
                  onClick: () => onTap(one),
                },
                h(
                  'i',
                  { 'aria-hidden': 'true' },
                  one.state === 'gone'
                    ? h(Icon, { name: 'check', size: 26 })
                    : [...String(one.name || '؟').trim()][0]
                ),
                h('span', null, one.name),
                one.note && h('small', null, one.note)
              )
            )
          )
        )
      )
    )
  )

// ---- a month of nights -----------------------------------------------------

const WEEK = () =>
  tr(
    'أحد اثنين ثلاثاء أربعاء خميس جمعة سبت',
    'Sun Mon Tue Wed Thu Fri Sat'
  ).split(' ')
const isoDay = (month, day) => `${month}-${pad(day)}`
const shiftMonth = (month, by) => {
  const [year, number] = month.split('-').map(Number)
  const date = new Date(year, number - 1 + by, 1)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}`
}

/**
 * One place for one month; drag over free nights to choose them. `bookings`:
 * `[{ id, from, to, title }]` where `to` is the last night; `price(date)` is
 * written on a free night; `value` is `{ from, to }`. `onChange({ from, to,
 * nights, free, total })`, `onPick(booking)`, `onMonth('2027-02')`.
 */
const MonthBoard = ({
  month = kit.today().slice(0, 7),
  bookings,
  price,
  value,
  selected,
  onChange,
  onPick,
  onMonth,
}) => {
  const start = useRef(null)
  const [year, number] = month.split('-').map(Number)
  const offset = new Date(year, number - 1, 1).getDay()
  const length = new Date(year, number, 0).getDate()
  const list = Array.from({ length }, (_, i) => isoDay(month, i + 1))
  const weekday = (date) => (offset + Number(date.slice(8)) - 1) % 7
  const clean = bookings.map((item) => ({
    item,
    from: String(item.from).slice(0, 10),
    to: String(item.to || item.from).slice(0, 10),
  }))
  const on = (date) => clean.find((one) => date >= one.from && date <= one.to)
  const closed = (date) => date < kit.today() && !on(date)

  const choose = (one, other) => {
    const [from, to] = [one, other].sort()
    const nights = list.filter((date) => date >= from && date <= to)
    onChange({
      from,
      to,
      nights: nights.length,
      free: !nights.some((date) => on(date) || closed(date)),
      total: price
        ? nights.reduce((sum, date) => sum + kit.toNumber(price(date)), 0)
        : null,
    })
  }
  // The first tap is one night and the next tap ends the stay.
  const next = (date) =>
    value && value.from === value.to && date !== value.from ? value.from : date
  const press = (date) => (event) => {
    if (event.button || !onChange || on(date) || closed(date)) return
    start.current = next(date)
    choose(start.current, date)
    const { target, pointerId } = event
    if (target.hasPointerCapture && target.hasPointerCapture(pointerId)) {
      target.releasePointerCapture(pointerId)
    }
    let seen = date
    const follow = (now) => {
      const under = document.elementFromPoint(now.clientX, now.clientY)
      const cell = under && under.closest('[data-day]')
      if (!cell || cell.dataset.day === seen) return
      seen = cell.dataset.day
      choose(start.current, seen)
    }
    const stop = () => {
      window.removeEventListener('pointermove', follow)
      window.removeEventListener('pointerup', stop)
      window.removeEventListener('pointercancel', stop)
    }
    window.addEventListener('pointermove', follow)
    window.addEventListener('pointerup', stop)
    window.addEventListener('pointercancel', stop)
  }
  const click = (date) => (event) => {
    const taken = on(date)
    if (taken) {
      if (onPick) onPick(taken.item)
      // From the keyboard no pointer came before the click.
    } else if (event.detail === 0 && onChange && !closed(date)) {
      choose(next(date), date)
    }
  }
  return h(
    'section',
    { class: 'jd-month', 'aria-label': fmt.month(month) },
    h(
      'header',
      null,
      h('h2', null, fmt.month(month)),
      onMonth &&
        h(
          'div',
          null,
          h(kit.IconButton, {
            icon: 'back',
            label: tr('الشهر السابق', 'Previous month'),
            onClick: () => onMonth(shiftMonth(month, -1)),
          }),
          h(kit.IconButton, {
            icon: 'next',
            label: tr('الشهر التالي', 'Next month'),
            onClick: () => onMonth(shiftMonth(month, 1)),
          })
        )
    ),
    h(
      'div',
      { class: 'jd-month__days' },
      WEEK().map((name) =>
        h('span', { key: name, 'aria-hidden': 'true' }, name)
      ),
      list.map((date) => {
        const taken = on(date)
        const day = Number(date.slice(8))
        const chosen = value && date >= value.from && date <= value.to
        const clash = chosen && value.free === false
        // The name starts where the stay does, and again on a new row.
        const starts =
          taken && (date === taken.from || day === 1 || weekday(date) === 0)
        const until =
          taken && taken.to < list[length - 1] ? taken.to : list[length - 1]
        const width =
          starts &&
          Math.min(Number(until.slice(8)) - day + 1, 7 - weekday(date))
        const cost = !taken && !closed(date) && price ? price(date) : null
        return h(
          'button',
          {
            type: 'button',
            key: date,
            'data-day': date,
            disabled: closed(date),
            style: day === 1 ? { gridColumnStart: offset + 1 } : undefined,
            'aria-pressed': String(
              Boolean(chosen || (taken && taken.item.id === selected))
            ),
            'aria-label': [
              `${WEEK()[weekday(date)]} ${fmt.date(date)}`,
              taken
                ? `${tr('محجوز', 'taken')}: ${taken.item.title}`
                : cost && fmt.number(cost),
            ]
              .filter(Boolean)
              .join(tr('، ', ', ')),
            class: cx(
              taken && 'is-taken',
              taken && date === taken.from && 'is-first',
              taken && date === taken.to && 'is-last',
              taken && taken.item.id === selected && 'is-open',
              chosen && 'is-chosen',
              chosen && date === value.from && 'is-first',
              chosen && date === value.to && 'is-last',
              clash && 'is-clash',
              date === kit.today() && 'is-today'
            ),
            onPointerDown: press(date),
            onClick: click(date),
          },
          h('b', null, day),
          starts
            ? h(
                'span',
                { class: 'jd-month__who', style: { '--wide': width } },
                taken.item.title
              )
            : cost !== null &&
                cost !== undefined &&
                h('small', null, fmt.number(cost))
        )
      })
    )
  )
}

Object.assign(kit.ui, {
  clock,
  DayBoard,
  TicketWall,
  StockShelf,
  BuildingFront,
  AmountBar,
  PeopleRings,
  MonthBoard,
})
