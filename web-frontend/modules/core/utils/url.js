export function isRelativeUrl(url) {
  const absoluteUrlRegExp = /^(?:[a-z+]+:)?\/\//i
  return !absoluteUrlRegExp.test(url)
}

export function addQueryParamsToRedirectUrl(url, params) {
  const parsedUrl = new URL(url)

  for (const [key, value] of Object.entries(params)) {
    if (['language'].includes(key)) {
      parsedUrl.searchParams.append(key, value)
    }
  }

  if (params.original && isRelativeUrl(params.original)) {
    parsedUrl.searchParams.append('original', params.original)
  }

  if (params.invitationToken) {
    parsedUrl.searchParams.append(
      'workspace_invitation_token',
      params.invitationToken
    )
  }

  return parsedUrl.toString()
}

// Schemes that are a link without `//`. Another one is only recognized with it,
// because `example.com:8080` looks like a scheme too.
const PLAIN_URL_PROTOCOLS = ['mailto:', 'tel:', 'sms:']

// Schemes that run script or open content with the origin of this page. Any other
// one belongs to an application, like `slack://` or `whatsapp://`.
const DANGEROUS_URL_PROTOCOLS = [
  'javascript:',
  'vbscript:',
  'data:',
  'blob:',
  'filesystem:',
  'file:',
]

/**
 * Returns the scheme of a URL in lower case, such as `https:`, or null when it has
 * none. Browsers ignore leading control characters and spaces, and any tab or
 * newline, so `java\tscript:` is read as `javascript:`.
 */
export function getUrlScheme(value) {
  // eslint-disable-next-line no-control-regex
  const stripped = String(value ?? '').replace(/[\x00-\x20]/g, '')
  const match = stripped.match(/^([a-zA-Z][a-zA-Z0-9+.-]*):/)
  return match ? `${match[1].toLowerCase()}:` : null
}

/**
 * Whether opening the URL can run script or show content as if it's part of this app.
 * Such a URL must never become the `href` of a link.
 */
export function hasDangerousUrlScheme(value) {
  return DANGEROUS_URL_PROTOCOLS.includes(getUrlScheme(value))
}

export function ensureUrlProtocol(value) {
  const scheme = getUrlScheme(value)
  if (
    PLAIN_URL_PROTOCOLS.includes(scheme) ||
    (/^ *[a-z][a-z0-9+.-]*:\/\//i.test(value) && !hasDangerousUrlScheme(value))
  ) {
    return value
  }
  // Protocol-relative URLs only need the scheme, not another `//`.
  if (String(value).startsWith('//')) {
    return `https:${value}`
  }
  // Anything else gets https, so that `javascript://` can't run as a link.
  return `https://${value}`
}

/**
 * Parses a comma-separated list of URLs and extracts their hostnames.
 * @param {string} urlsString - Comma-separated list of URLs
 * @returns {string[]} Array of hostnames extracted from valid URLs
 */
export function parseHostnamesFromUrls(urlsString) {
  if (!urlsString) return []

  return urlsString
    .split(',')
    .map((url) => url.trim())
    .filter((url) => url !== '')
    .map((url) => {
      try {
        return new URL(url).hostname
      } catch (e) {
        console.warn(`Invalid URL in JADAWEL_EXTRA_PUBLIC_URLS: ${url}`)
        return null
      }
    })
    .filter((hostname) => hostname !== null)
}
