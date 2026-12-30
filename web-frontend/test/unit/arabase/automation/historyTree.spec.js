import {
  buildHistoryTree,
  canBeStopped,
  hasError,
  lastTry,
} from '@jadawel/modules/arabase/automation/historyTree'

let id = 0
const history = (node, extra = {}) => ({
  id: ++id,
  node,
  status: 'success',
  attempt: 1,
  parent_node_id: null,
  iteration: 0,
  ...extra,
})

describe('buildHistoryTree', () => {
  test('a retried step is one entry with every try', () => {
    const tree = buildHistoryTree([
      history(1),
      history(2, { status: 'retried' }),
      history(2, { status: 'error', attempt: 2 }),
    ])
    expect(tree.map((entry) => entry.nodeId)).toEqual([1, 2])
    expect(tree[1].tries.map((t) => t.status)).toEqual(['retried', 'error'])
    expect(lastTry(tree[1]).status).toBe('error')
  })

  test('a step that runs again later has its own entry', () => {
    const tree = buildHistoryTree([history(1), history(2), history(1)])
    expect(tree.map((entry) => entry.nodeId)).toEqual([1, 2, 1])
  })

  test('steps in nested loops are placed under the right iteration', () => {
    const outer = (n) => ({ parent_node_id: 1, iteration: n })
    const inner = (n) => ({ parent_node_id: 2, iteration: n })
    const tree = buildHistoryTree([
      history(1),
      history(2, outer(0)),
      history(3, inner(0)),
      history(3, inner(1)),
      history(2, outer(1)),
      history(3, { ...inner(0), status: 'error' }),
    ])
    expect(tree).toHaveLength(1)
    const [first, second] = tree[0].iterations
    expect(first.entries[0].iterations).toHaveLength(2)
    expect(second.entries[0].iterations).toHaveLength(1)
    expect(hasError(first.entries[0])).toBe(false)
    expect(hasError(tree[0])).toBe(true)
  })

  test('an empty history has no entries', () => {
    expect(buildHistoryTree(undefined)).toEqual([])
  })
})

describe('canBeStopped', () => {
  test.each([
    ['started', [], true],
    ['error', ['error', 'waiting'], true],
    ['error', ['error', 'success'], false],
    ['success', undefined, false],
  ])('a run that is %s with steps %s: %s', (status, steps, expected) => {
    const run = {
      status,
      node_histories: steps?.map((status) => history(1, { status })),
    }
    expect(canBeStopped(run)).toBe(expected)
  })
})
