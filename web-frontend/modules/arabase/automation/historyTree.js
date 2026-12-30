/**
 * Arranges the node histories of a run the way they are shown: one entry each time a
 * step ran, in the order it happened. A step that failed and was retried is one entry
 * with several tries. A step that ran again because of a "Go to" step has an entry for
 * each time. The steps in a loop are in the iterations of the entry of that loop.
 *
 * @param {Array} nodeHistories - The node histories, in the order they started.
 * @returns {Array} The entries of the steps that are not in a loop. An entry is
 *   `{ key, nodeId, tries, iterations }` and an iteration is `{ iteration, entries }`.
 */
export const buildHistoryTree = (nodeHistories) => {
  const roots = []
  const lastEntryOfNode = {}

  for (const history of nodeHistories || []) {
    const parent = lastEntryOfNode[history.parent_node_id]
    let entries = roots
    if (parent) {
      const number = history.iteration ?? 0
      let iteration = parent.iterations.find((i) => i.iteration === number)
      if (!iteration) {
        iteration = { iteration: number, entries: [] }
        parent.iterations.push(iteration)
      }
      entries = iteration.entries
    }

    const previous = entries[entries.length - 1]
    if (previous?.nodeId === history.node && history.attempt > 1) {
      previous.tries.push(history)
      continue
    }

    const entry = {
      key: history.id,
      nodeId: history.node,
      tries: [history],
      iterations: [],
    }
    entries.push(entry)
    lastEntryOfNode[history.node] = entry
  }

  return roots
}

/** The try that decided how the step ended. */
export const lastTry = (entry) => entry.tries[entry.tries.length - 1]

/** Whether the step itself failed, or a step in one of its iterations. */
export const hasError = (entry) =>
  lastTry(entry).status === 'error' ||
  entry.iterations.some((iteration) => iteration.entries.some(hasError))

/**
 * Whether a run can be stopped. One that failed can still be waiting in a later
 * iteration of a loop, and goes on after that.
 */
export const canBeStopped = (run) =>
  run.status === 'started' ||
  (run.node_histories || []).some(({ status }) => status === 'waiting')

const STATUS_BADGES = {
  success: { color: 'green', label: 'historySidePanel.statusSuccessBadge' },
  error: { color: 'red', label: 'historySidePanel.statusErrorBadge' },
  retried: { color: 'yellow', label: 'automationRun.statusRetried' },
  started: { color: 'cyan', label: 'automationRun.statusStarted' },
  waiting: { color: 'cyan', label: 'automationRun.statusWaiting' },
  cancelled: { color: 'neutral', label: 'historySidePanel.statusCancelled' },
}

/** The color and the locale key of the badge of a node history status. */
export const statusBadge = (status) =>
  STATUS_BADGES[status] || STATUS_BADGES.success
