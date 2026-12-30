/* global kit */
// Bar, line and donut charts in plain SVG.

const { preact, hooks, say, cx, fmt } = kit
const { h, Fragment } = preact
const { useState, useEffect, useRef } = hooks
const { Button, EmptyState } = kit

const COLORS = 6
const color = (index) => `var(--jd-chart-${(index % COLORS) + 1})`

/** Round steps (1, 2, 2.5, 5 × 10ⁿ) from the lowest to the highest value. */
const ticksFor = (low, high) => {
  const span = high - low || Math.abs(high) || 1
  const power = 10 ** Math.floor(Math.log10(span / 4))
  const step = [1, 2, 2.5, 5, 10].find((n) => n * power * 4 >= span) * power
  const ticks = []
  for (let n = Math.floor(low / step); n <= Math.ceil(high / step); n++) {
    ticks.push(Math.round(n * step * 1e6) / 1e6)
  }
  return ticks
}
/** A bar: rounded where the value ends, square on the baseline. */
const barPath = (x, y, width, height, down) => {
  const r = Math.min(4, width / 2, height)
  return down
    ? `M${x} ${y}v${height - r}q0 ${r} ${r} ${r}h${width - 2 * r}q${r} 0 ${r} ${-r}v${r - height}z`
    : `M${x} ${y + height}v${r - height}q0 ${-r} ${r} ${-r}h${width - 2 * r}q${r} 0 ${r} ${r}v${height - r}z`
}

const useWidth = () => {
  const ref = useRef(null)
  const [width, setWidth] = useState(480)
  useEffect(() => {
    const measure = () => {
      const now = ref.current && ref.current.clientWidth
      if (now) setWidth(now)
    }
    measure()
    if (!window.ResizeObserver) return undefined
    const observer = new ResizeObserver(measure)
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, width]
}

/**
 * `{ type: 'bar' | 'line' | 'donut', data, label, format, height }`.
 * `data` is `[{ label, value }]`; for several series, `data` is the labels and
 * `series` is `[{ name, values }]`. `label` says what the chart shows.
 */
const Chart = ({
  type = 'bar',
  data = [],
  series,
  label,
  format = (value) => fmt.number(value),
  height = 240,
}) => {
  const [asTable, setAsTable] = useState(false)
  const labels = data.map((item) =>
    item && typeof item === 'object' ? item.label : item
  )
  const sets = (
    series || [
      { name: label || say('value'), values: data.map((d) => d.value) },
    ]
  ).map((set) => ({
    name: set.name,
    values: labels.map((_, index) => kit.toNumber(set.values[index])),
  }))
  const blank =
    !labels.length || sets.every((set) => set.values.every((value) => !value))
  if (blank) return h(EmptyState, { icon: 'chart', title: say('noData') })

  const Plot = type === 'donut' ? Donut : Plane
  return h(
    'figure',
    { class: 'jd-chart', 'aria-label': label },
    asTable
      ? h(ChartTable, { labels, sets, format })
      : h(Plot, { type, labels, sets, format, height, label }),
    h(
      'div',
      { class: 'jd-chart__foot' },
      sets.length > 1 &&
        h(
          'ul',
          { class: 'jd-legend' },
          sets.map((set, index) =>
            h(
              'li',
              { key: set.name },
              h('i', { style: { background: color(index) } }),
              set.name
            )
          )
        ),
      h(
        Button,
        {
          small: true,
          kind: 'ghost',
          icon: asTable ? 'chart' : 'table',
          onClick: () => setAsTable(!asTable),
        },
        say(asTable ? 'showChart' : 'showTable')
      )
    )
  )
}

const ChartTable = ({ labels, sets, format }) =>
  h(
    'div',
    { class: 'jd-table__scroll' },
    h(
      'table',
      null,
      h(
        'thead',
        null,
        h(
          'tr',
          null,
          h('th', { scope: 'col' }, say('category')),
          sets.map((set) =>
            h('th', { scope: 'col', class: 'is-end' }, set.name)
          )
        )
      ),
      h(
        'tbody',
        null,
        labels.map((name, index) =>
          h(
            'tr',
            { key: index },
            h('th', { scope: 'row' }, name),
            sets.map((set) =>
              h('td', { class: 'is-end' }, format(set.values[index]))
            )
          )
        )
      )
    )
  )

const describe = (labels, sets, format) =>
  labels
    .map(
      (name, index) =>
        `${name}: ${sets.map((set) => format(set.values[index])).join(' / ')}`
    )
    .join('; ')

/** Bars and lines. Time and categories run in the reading direction. */
const Plane = ({ type, labels, sets, format, height, label }) => {
  const [ref, width] = useWidth()
  const [active, setActive] = useState(null)
  const rtl = kit.isRtl()
  const all = sets.flatMap((set) => set.values)
  const ticks = ticksFor(Math.min(0, ...all), Math.max(0, ...all))
  const low = ticks[0]
  const high = ticks[ticks.length - 1]
  const tickText = ticks.map((tick) => fmt.compact(tick))
  const axis = 14 + 6.5 * Math.max(...tickText.map((text) => text.length))
  const top = 22
  const bottom = 28
  const band = (width - axis - 4) / labels.length
  const x = (index) => {
    const along = axis + band * (index + 0.5)
    return rtl ? width - along : along
  }
  const y = (value) =>
    top + ((high - value) / (high - low || 1)) * (height - top - bottom)

  // A bar is at most 24px thick; the rest of its slot stays air.
  const thick = Math.max(
    2,
    Math.min(24, (band * 0.7 - 2 * (sets.length - 1)) / sets.length)
  )
  const group = thick * sets.length + 2 * (sets.length - 1)
  // Names are thinned out before they can touch.
  const longest = Math.max(...labels.map((name) => String(name).length))
  const every = Math.max(1, Math.ceil((longest * 7 + 10) / band))
  const peak = Math.max(...all)
  const marksValue = (index, value) =>
    sets.length === 1 &&
    (type === 'line' ? index === labels.length - 1 : value === peak)

  const point = (event) => {
    const box = ref.current.getBoundingClientRect()
    const from = rtl ? box.right - event.clientX : event.clientX - box.left
    const index = Math.floor((from - axis) / band)
    setActive(index >= 0 && index < labels.length ? index : null)
  }
  const onKeyDown = (event) => {
    const forward = rtl ? 'ArrowLeft' : 'ArrowRight'
    const backward = rtl ? 'ArrowRight' : 'ArrowLeft'
    if (event.key === 'Escape') return setActive(null)
    if (event.key !== forward && event.key !== backward) return undefined
    event.preventDefault()
    const next = active === null ? 0 : active + (event.key === forward ? 1 : -1)
    return setActive(Math.min(labels.length - 1, Math.max(0, next)))
  }

  return h(
    'div',
    {
      ref,
      class: 'jd-plot',
      style: { height: `${height}px` },
      tabIndex: 0,
      role: 'img',
      'aria-label': `${label || ''} ${describe(labels, sets, format)}`.trim(),
      onPointerMove: point,
      onPointerDown: point,
      onPointerLeave: () => setActive(null),
      onBlur: () => setActive(null),
      onKeyDown,
    },
    h(
      'svg',
      { width, height, viewBox: `0 0 ${width} ${height}`, direction: 'ltr' },
      ticks.map((tick, index) =>
        h(
          Fragment,
          { key: tick },
          h('line', {
            class: tick === 0 ? 'jd-axis' : 'jd-gridline',
            x1: rtl ? 0 : axis,
            x2: rtl ? width - axis : width,
            y1: y(tick),
            y2: y(tick),
          }),
          h(
            'text',
            {
              class: 'jd-tick',
              x: rtl ? width : axis - 8,
              y: y(tick) + 4,
              'text-anchor': 'end',
            },
            tickText[index]
          )
        )
      ),
      labels.map(
        (name, index) =>
          index % every === 0 &&
          h(
            'text',
            {
              key: index,
              class: cx('jd-tick', active === index && 'is-on'),
              x: x(index),
              y: height - 8,
              'text-anchor': 'middle',
            },
            name
          )
      ),
      type === 'line' &&
        active !== null &&
        h('line', {
          class: 'jd-crosshair',
          x1: x(active),
          x2: x(active),
          y1: top,
          y2: height - bottom,
        }),
      sets.map((set, s) => {
        const points = set.values.map((value, i) => [x(i), y(value)])
        const path = points.map((p) => p.join(' ')).join('L')
        return h(
          'g',
          { key: set.name, style: { '--jd-mark': color(s) } },
          type === 'line'
            ? [
                sets.length === 1 &&
                  h('path', {
                    class: 'jd-area',
                    d: `M${points[0][0]} ${y(0)}L${path}L${points[points.length - 1][0]} ${y(0)}z`,
                  }),
                h('path', { class: 'jd-line', d: `M${path}` }),
                points.map(
                  ([px, py], i) =>
                    (i === active || i === points.length - 1) &&
                    h('circle', { class: 'jd-dot', cx: px, cy: py, r: 4.5 })
                ),
              ]
            : set.values.map((value, i) => {
                const offset = s * (thick + 2)
                const left = rtl
                  ? x(i) + group / 2 - offset - thick
                  : x(i) - group / 2 + offset
                const from = Math.min(y(value), y(0))
                const size = Math.abs(y(value) - y(0))
                return (
                  size > 0 &&
                  h('path', {
                    class: cx(
                      'jd-bar',
                      active !== null && active !== i && 'is-dim'
                    ),
                    d: barPath(left, from, thick, size, value < 0),
                  })
                )
              }),
          active === null &&
            set.values.map(
              (value, i) =>
                marksValue(i, value) &&
                h(
                  'text',
                  {
                    class: 'jd-mark-label',
                    x: Math.min(width - 30, Math.max(30, x(i))),
                    y: y(Math.max(0, value)) - 9,
                    'text-anchor': 'middle',
                  },
                  fmt.compact(value)
                )
            )
        )
      })
    ),
    active !== null &&
      h(Tip, {
        x: x(active),
        width,
        title: labels[active],
        rows: sets.map((set, s) => ({
          name: sets.length > 1 ? set.name : '',
          value: format(set.values[active]),
          color: color(s),
        })),
      })
  )
}

const Tip = ({ x, width, title, rows }) =>
  h(
    'div',
    {
      class: 'jd-tip',
      role: 'status',
      // Physical on purpose: `x` is a place on the drawing, not a side.
      style: { left: `${Math.min(width - 80, Math.max(80, x))}px` },
    },
    h('span', { class: 'jd-muted' }, title),
    rows.map((row) =>
      h(
        'span',
        { key: row.name, class: 'jd-tip__row' },
        h('i', { style: { background: row.color } }),
        h('strong', null, row.value),
        row.name
      )
    )
  )

/** Parts of a whole. Past six parts, the smallest are gathered into one. */
const Donut = ({ labels, sets, format, label }) => {
  const [active, setActive] = useState(null)
  let parts = labels
    .map((name, slot) => ({
      name,
      slot,
      value: Math.max(0, sets[0].values[slot]),
    }))
    .filter((part) => part.value > 0)
  if (parts.length > COLORS) {
    const sorted = [...parts].sort((a, b) => b.value - a.value)
    const kept = sorted.slice(0, COLORS - 1)
    const rest = parts.filter((part) => !kept.includes(part))
    parts = [
      ...kept.map((part, slot) => ({ ...part, slot })),
      {
        name: kit.tr('أخرى', 'Other'),
        value: rest.reduce((total, part) => total + part.value, 0),
        other: true,
      },
    ]
  }
  const total = parts.reduce((sum, part) => sum + part.value, 0)
  const radius = 54
  const around = 2 * Math.PI * radius
  const gap = parts.length > 1 ? 2 : 0
  let turned = 0
  const paint = (part) => (part.other ? 'var(--jd-faint)' : color(part.slot))
  const share = (part) => `${Math.round((part.value / total) * 100)}%`
  const middle = active === null ? null : parts[active]
  return h(
    'div',
    { class: 'jd-donut' },
    h(
      'svg',
      {
        viewBox: '0 0 140 140',
        role: 'img',
        'aria-label': `${label || ''} ${parts
          .map((part) => `${part.name}: ${format(part.value)}`)
          .join('; ')}`.trim(),
      },
      h(
        'g',
        {
          transform: `rotate(-90 70 70)${kit.isRtl() ? ' translate(0 140) scale(1 -1)' : ''}`,
        },
        parts.map((part, index) => {
          const length = (part.value / total) * around
          const slice = h('circle', {
            key: part.name,
            cx: 70,
            cy: 70,
            r: radius,
            fill: 'none',
            class: cx(active !== null && active !== index && 'is-dim'),
            style: { stroke: paint(part) },
            'stroke-width': 18,
            'stroke-dasharray': `${Math.max(1, length - gap)} ${around}`,
            'stroke-dashoffset': -turned,
            onPointerEnter: () => setActive(index),
            onPointerLeave: () => setActive(null),
          })
          turned += length
          return slice
        })
      ),
      h(
        'text',
        { class: 'jd-donut__total', x: 70, y: 70, 'text-anchor': 'middle' },
        fmt.compact(middle ? middle.value : total)
      ),
      h(
        'text',
        { class: 'jd-tick', x: 70, y: 86, 'text-anchor': 'middle' },
        middle ? share(middle) : say('total')
      )
    ),
    h(
      'ul',
      { class: 'jd-donut__legend' },
      parts.map((part, index) =>
        h(
          'li',
          {
            key: part.name,
            class: active === index ? 'is-on' : '',
            onPointerEnter: () => setActive(index),
            onPointerLeave: () => setActive(null),
          },
          h('i', { style: { background: paint(part) } }),
          h('span', null, part.name),
          h('strong', null, format(part.value)),
          h('span', { class: 'jd-muted' }, share(part))
        )
      )
    )
  )
}

Object.assign(kit.ui, { Chart })
