import { installStorageFallback } from '@jadawel/modules/core/utils/sandboxedStorage'

const denied = () => {
  throw new DOMException('The document is sandboxed', 'SecurityError')
}

/** A window as Chrome shows it to a page in a sandbox without its own origin. */
const sandboxedWindow = () => {
  class FakeDocument {
    get cookie() {
      return denied()
    }

    set cookie(_value) {
      denied()
    }
  }
  const target = { document: new FakeDocument() }
  for (const name of ['localStorage', 'sessionStorage']) {
    Object.defineProperty(target, name, { configurable: true, get: denied })
  }
  return target
}

describe('installStorageFallback', () => {
  test('keeps cookies in memory in a sandboxed frame', () => {
    const { document } = installed(sandboxedWindow())

    expect(document.cookie).toBe('')
    document.cookie = 'a=1; Path=/; SameSite=Lax; Secure'
    document.cookie = 'b=x%3Dy=z; Max-Age=60'
    expect(document.cookie).toBe('a=1; b=x%3Dy=z')
    document.cookie = 'a=2'
    expect(document.cookie).toBe('a=2; b=x%3Dy=z')
    document.cookie = 'a=; Max-Age=0; Path=/'
    document.cookie = 'b=; Expires=Thu, 01 Jan 1970 00:00:00 GMT'
    expect(document.cookie).toBe('')
  })

  test.each(['localStorage', 'sessionStorage'])(
    'keeps %s in memory in a sandboxed frame',
    (name) => {
      const storage = installed(sandboxedWindow())[name]

      expect(storage.getItem('key')).toBeNull()
      storage.setItem('key', 1)
      expect(storage.getItem('key')).toBe('1')
      expect(storage.length).toBe(1)
      expect(storage.key(0)).toBe('key')
      storage.removeItem('key')
      expect(storage.getItem('key')).toBeNull()
      storage.setItem('other', 'x')
      storage.clear()
      expect(storage.length).toBe(0)
    }
  )

  test('leaves a normal page alone', () => {
    const { localStorage, sessionStorage } = window

    installStorageFallback(window)

    expect(Object.hasOwn(document, 'cookie')).toBe(false)
    expect(window.localStorage).toBe(localStorage)
    expect(window.sessionStorage).toBe(sessionStorage)
  })

  test('does nothing on the server', () => {
    expect(() => installStorageFallback(undefined)).not.toThrow()
  })
})

function installed(target) {
  installStorageFallback(target)
  return target
}
