import { isWebFrontendHostname } from '@jadawel/modules/core/utils/publishedSite'

describe('isWebFrontendHostname', () => {
  const config = {
    publicWebFrontendUrl: 'https://jadawl.site:8443/',
    extraPublicWebFrontendHostnames: ['Studio.example.com'],
  }

  test.each([
    'jadawl.site',
    'JADAWL.site',
    'jadawl.site.',
    'studio.example.com',
  ])('recognizes %s', (hostname) => {
    expect(isWebFrontendHostname(hostname, config)).toBe(true)
  })

  test.each(['shop.example.com', 'app.jadawl.site', 'jadawl.site.evil.com'])(
    'does not claim %s',
    (hostname) => {
      expect(isWebFrontendHostname(hostname, config)).toBe(false)
    }
  )

  test.each([
    ['no hostname', '', config],
    ['no config', 'shop.example.com', undefined],
    ['no frontend URL', 'shop.example.com', {}],
    [
      'an invalid frontend URL',
      'shop.example.com',
      { publicWebFrontendUrl: 'jadawl' },
    ],
    [
      'an unparsed list',
      'shop.example.com',
      { ...config, extraPublicWebFrontendHostnames: '["a.example.com"' },
    ],
  ])('fails closed with %s', (_name, hostname, publicConfig) => {
    expect(isWebFrontendHostname(hostname, publicConfig)).toBe(true)
  })

  test('accepts a configuration without additional hostnames', () => {
    const { publicWebFrontendUrl } = config
    expect(
      isWebFrontendHostname('shop.example.com', { publicWebFrontendUrl })
    ).toBe(false)
  })
})
