const isBlocked = (read) => {
  try {
    read()
    return false
  } catch {
    return true
  }
}

class MemoryStorage {
  #items = new Map()

  get length() {
    return this.#items.size
  }

  key(index) {
    return [...this.#items.keys()][index] ?? null
  }

  getItem(key) {
    return this.#items.get(String(key)) ?? null
  }

  setItem(key, value) {
    this.#items.set(String(key), String(value))
  }

  removeItem(key) {
    this.#items.delete(String(key))
  }

  clear() {
    this.#items.clear()
  }
}

const createCookieJar = () => {
  const cookies = new Map()

  return {
    configurable: true,
    get: () => [...cookies].map((cookie) => cookie.join('=')).join('; '),
    set: (cookie) => {
      const [pair, ...attributes] = String(cookie).split(';')
      const [name, ...value] = pair.split('=')
      const expired = attributes.some((attribute) => {
        const [key, content] = attribute.split('=')
        switch (key.trim().toLowerCase()) {
          case 'max-age':
            return Number(content) <= 0
          case 'expires':
            return Date.parse(content) <= Date.now()
          default:
            return false
        }
      })

      if (expired) {
        cookies.delete(name.trim())
      } else {
        cookies.set(name.trim(), value.join('=').trim())
      }
    },
  }
}

/**
 * A public form or shared view can be shown in an iframe with a `sandbox` that
 * withholds the origin of Jadawel. Reading `document.cookie`, `localStorage` or
 * `sessionStorage` throws there, which stops the application while it boots. This
 * replaces the blocked ones with an empty copy in memory that lasts as long as the
 * page. It doesn't give access to the real ones, and a normal page isn't touched.
 *
 * @param {Window} target The window to check, undefined on the server.
 */
export const installStorageFallback = (target) => {
  if (!target?.document) {
    return
  }

  if (isBlocked(() => target.document.cookie)) {
    Object.defineProperty(target.document, 'cookie', createCookieJar())
  }

  for (const name of ['localStorage', 'sessionStorage']) {
    if (isBlocked(() => target[name])) {
      Object.defineProperty(target, name, {
        configurable: true,
        value: new MemoryStorage(),
      })
    }
  }
}
