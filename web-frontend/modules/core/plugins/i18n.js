import moment from '@jadawel/modules/core/moment'
import { installStorageFallback } from '@jadawel/modules/core/utils/sandboxedStorage'

// Not in `setup`: the plugin of `@nuxtjs/i18n` runs before this one and reads the
// locale cookie, while every plugin file is evaluated before the first one runs.
installStorageFallback(globalThis.window)

export default defineNuxtPlugin({
  name: 'i18n',
  async setup(nuxtApp) {
    const { $i18n } = nuxtApp

    moment.locale($i18n.locale.value)

    const loadFallbackIfNeeded = async (locale) => {
      if (locale !== 'en') {
        try {
          $i18n.fallbackLocale.value = 'en'
          await $i18n.loadLocaleMessages('en')
        } catch (error) {
          console.warn('Failed to load fallback locale messages:', error)
        }
      }
    }

    // Use watch to react to client side locale switch
    watch($i18n.locale, async (newLocale, oldLocale) => {
      moment.locale(newLocale)
      await loadFallbackIfNeeded(newLocale)
    })

    await loadFallbackIfNeeded($i18n.locale.value)
  },
})
