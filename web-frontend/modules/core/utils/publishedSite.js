const normalizeHostname = (hostname) =>
  String(hostname ?? '')
    .toLowerCase()
    .replace(/\.$/, '')

/**
 * Whether the hostname serves Jadawel itself, as opposed to a published
 * application. Ports are left out because cookies ignore them, so any port of a
 * Jadawel hostname can read the session of a signed-in user.
 *
 * Fails closed: when the configuration can't be read, every hostname counts as one
 * of Jadawel's.
 *
 * @param {string} hostname The hostname to check.
 * @param {object} publicConfig The public runtime config.
 */
export const isWebFrontendHostname = (hostname, publicConfig) => {
  const candidate = normalizeHostname(hostname)
  const extraHostnames = publicConfig?.extraPublicWebFrontendHostnames || []

  if (!candidate || !Array.isArray(extraHostnames)) {
    return true
  }

  try {
    return [
      new URL(publicConfig.publicWebFrontendUrl).hostname,
      ...extraHostnames,
    ].some((frontend) => normalizeHostname(frontend) === candidate)
  } catch {
    return true
  }
}
