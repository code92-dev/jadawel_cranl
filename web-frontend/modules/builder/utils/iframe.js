import { isWebFrontendHostname } from '@jadawel/modules/core/utils/publishedSite'

/** What author HTML gets in the editor, where the iframe can't be used anyway. */
export const EDITOR_EMBED_SANDBOX = 'allow-scripts'

/**
 * What author HTML and Jadawel's own pages get on a Jadawel hostname. Never add
 * `allow-same-origin`: the session cookie is readable by any script that has the
 * origin of Jadawel.
 */
export const RESTRICTED_SANDBOX = 'allow-scripts allow-forms allow-popups'

/**
 * What an external site gets. It keeps its own origin, which maps, videos and forms
 * need for their cookies and storage, but can't navigate the page that embeds it.
 */
export const EXTERNAL_SANDBOX = `${RESTRICTED_SANDBOX} allow-same-origin allow-popups-to-escape-sandbox allow-modals allow-downloads allow-presentation`

// The name `UserFileHandler` gives an upload. The media server sends these with
// their own PDF content type and a `sandbox` policy, so they can't run scripts.
const UPLOADED_PDF_REGEX = /^\/media\/user_files\/\w+\.pdf$/i

/**
 * Parses the URL of an iframe the way the browser does, which ignores leading
 * control characters and any tab or newline.
 *
 * @param {string} value The resolved URL.
 * @param {string} base The URL of the current page.
 * @returns {URL|null} The URL, or null if it isn't a http(s) one.
 */
export function parseIframeUrl(value, base) {
  if (!value) {
    return null
  }
  try {
    const url = new URL(value, base)
    return ['http:', 'https:'].includes(url.protocol) ? url : null
  } catch {
    return null
  }
}

/**
 * The `sandbox` attribute for an iframe showing a URL.
 *
 * @param {URL} url The URL of the iframe.
 * @param {object} options
 * @param {boolean} options.isPageRestricted Whether Jadawel serves this page.
 * @param {string} options.pageHostname The hostname of this page.
 * @param {object} options.publicConfig The public runtime config.
 * @returns {string|null} The permissions, or null for an iframe without a sandbox.
 */
export function getUrlSandbox(
  url,
  { isPageRestricted, pageHostname, publicConfig }
) {
  const isJadawel =
    isWebFrontendHostname(url.hostname, publicConfig) ||
    (isPageRestricted && url.hostname === pageHostname)

  // Chrome doesn't show a PDF in a sandboxed iframe, whatever the permissions are.
  const isPdf = isJadawel
    ? UPLOADED_PDF_REGEX.test(url.pathname)
    : /\.pdf$/i.test(url.pathname)
  if (isPdf) {
    return null
  }

  return isJadawel ? RESTRICTED_SANDBOX : EXTERNAL_SANDBOX
}
