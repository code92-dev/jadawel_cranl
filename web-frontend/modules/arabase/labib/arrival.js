const KEY = 'jadawel-labib-arrival'

function read(storage) {
  try {
    return JSON.parse(storage.getItem(KEY))
  } catch {
    return null
  }
}

/**
 * Whether an address is a page of this site. The browser is sent there, so unlike
 * `isRelativeUrl` this also refuses `javascript:` and `/\\elsewhere.example`.
 */
export function isOwnPath(value, origin) {
  try {
    return value.startsWith('/') && new URL(value, origin).origin === origin
  } catch {
    return false
  }
}

/**
 * What Labib sent the person here with. It arrives behind the `#` of the address,
 * which browsers never send to a server, and is kept for this tab only, so it is
 * still there when the person has to sign in to Jadawel first.
 *
 * `request` is the sign-in request of Labib, as in the address of the consent page.
 * `next` is the page to open when there is nothing to connect.
 */
export function takeArrival(location, storage) {
  const values = new URLSearchParams(location.hash.slice(1))
  if (!values.get('pass')) {
    return read(storage)
  }
  const next = values.get('next') || '/'
  const arrival = {
    pass: values.get('pass'),
    request: values.get('request') || '',
    next: isOwnPath(next, location.origin) ? next : '/',
  }
  try {
    storage.setItem(KEY, JSON.stringify(arrival))
  } catch {
    // Without storage it works all the same, except after a sign-in.
  }
  return arrival
}

export function forgetArrival(storage) {
  try {
    storage.removeItem(KEY)
  } catch {
    // Nothing was kept.
  }
}
