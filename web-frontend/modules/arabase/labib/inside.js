import { useRequestHeaders } from '#imports'

/**
 * Whether a browser is Labib's own window, which adds `LabibApp/<version>` to its name
 * (docs/LABIB_ACCOUNT.md). It only decides how a page looks: anyone can send that name,
 * but nobody can make someone else's browser send it.
 */
export function isLabibBrowser(userAgent) {
  return /(^| )LabibApp\//.test(userAgent || '')
}

/** The same for the browser this page is drawn for, on the server and in the browser. */
export function isInLabib() {
  return isLabibBrowser(
    import.meta.server
      ? useRequestHeaders(['user-agent'])['user-agent']
      : window.navigator.userAgent
  )
}
