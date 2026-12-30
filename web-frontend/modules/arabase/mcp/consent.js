import authenticated from '@jadawel/modules/core/middleware/authenticated'

/**
 * Route middleware of the consent page. A request that failed before the page was
 * reached is explained straight away, without a login first.
 */
export function authenticatedUnlessError(to, from) {
  if (to.query.error) {
    return
  }
  return authenticated(to, from)
}

/**
 * The query string of the app's sign-in request, which the backend puts in the
 * address as unpadded base64url. That survives the login redirect untouched,
 * unlike a query string inside a query string. Empty when it can't be read.
 */
export function decodeRequest(value) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9_-]+$/.test(value)) {
    return ''
  }
  const base64 = value.replace(/-/g, '+').replace(/_/g, '/')
  try {
    const bytes = Uint8Array.from(
      atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')),
      (character) => character.charCodeAt(0)
    )
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return ''
  }
}

/**
 * Whether the browser may be sent to the address the app is waiting at. An app can
 * have its own scheme, but an address that runs or shows content in this page's
 * place is never one.
 */
export function isSafeRedirect(url) {
  try {
    return !['javascript:', 'data:', 'blob:', 'vbscript:', 'file:'].includes(
      new URL(url).protocol
    )
  } catch {
    return false
  }
}
