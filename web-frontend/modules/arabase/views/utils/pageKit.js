/**
 * The interface kit a page gets as `window.jadawel.ui` when its app settings ask
 * for it (`"kit": true`). Loaded lazily by `HtmlPageView`, injected into the
 * page's <head> right after the runtime, and not counted in the page's 512 KB.
 *
 * @returns {string} The script, or an empty string while there is no kit.
 */
export function getPageKitScript() {
  return ''
}
