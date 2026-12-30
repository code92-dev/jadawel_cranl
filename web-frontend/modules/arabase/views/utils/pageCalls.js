/** The codes a page can get, as agreed in its runtime contract. */
export const PAGE_ERROR_CODES = [
  'not_allowed',
  'conflict',
  'invalid',
  'not_approved',
  'rate_limited',
  'offline',
  'failed',
]

const RETRY_DELAYS = [1000, 3000]

const wait = (time) => new Promise((resolve) => setTimeout(resolve, time))

/**
 * Runs one checked call from a page.
 *
 * When no answer came back the same request is sent again. That is safe for a
 * save too: it carries the same request id, so the server answers with the row
 * it already made instead of making another one.
 */
export async function runPageCall(
  service,
  viewId,
  call,
  delays = RETRY_DELAYS
) {
  const { method, table, rowId, values, version, requestId, query } = call
  const requests = {
    list: () => service.listRows(viewId, table, query),
    get: () => service.getRow(viewId, table, rowId),
    create: () => service.createRow(viewId, table, { values, requestId }),
    update: () =>
      service.updateRow(viewId, table, rowId, { values, version, requestId }),
  }
  for (let attempt = 0; ; attempt++) {
    try {
      const { data } = await requests[method]()
      return data
    } catch (error) {
      error.handler?.handled()
      if (error.response || attempt >= delays.length) {
        throw error
      }
      await wait(delays[attempt])
    }
  }
}

/**
 * The error a page gets: a code, a sentence in the person's language and what
 * the server said about the fields. Never the raw response.
 *
 * @param {Error|string} error What the call threw, or a code.
 * @param {Function} t The translate function.
 */
export function describePageError(error, t) {
  const known = typeof error === 'string' ? error : error?.pageCode
  if (known) {
    return { code: known, message: t(`pageApp.errors.${known}`) }
  }
  const response = error?.response
  if (!response) {
    // Only a request that got no answer is a connection problem.
    const code = error?.isAxiosError || error?.request ? 'offline' : 'failed'
    return { code, message: t(`pageApp.errors.${code}`) }
  }

  const data = response.data || {}
  let code = 'failed'
  if (PAGE_ERROR_CODES.includes(data.code)) {
    code = data.code
  } else if (response.status === 429) {
    code = 'rate_limited'
  }
  const reasons = ['row_not_found', 'request_reused', 'changed', 'stale']
  const described = {
    code,
    message: t(
      reasons.includes(data.reason)
        ? `pageApp.errors.${data.reason}`
        : `pageApp.errors.${code}`
    ),
  }
  if (data.fields) {
    const reasonsPerField = [
      'unknown',
      'read_only',
      'invalid_value',
      'invalid_filter',
      'invalid_sort',
    ]
    described.fields = Object.fromEntries(
      Object.entries(data.fields).map(([name, messages]) => [
        name,
        messages.map((message) =>
          reasonsPerField.includes(message)
            ? t(`pageApp.fieldErrors.${message}`)
            : message
        ),
      ])
    )
  }
  if (data.current) {
    described.current = data.current
  }
  return described
}
