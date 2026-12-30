import { getTokenIfEnoughTimeLeft } from '@jadawel/modules/core/utils/auth'

export default defineNuxtRouteMiddleware(async () => {
  const nuxtApp = useNuxtApp()
  const store = nuxtApp.$store
  const event = import.meta.server ? useRequestEvent() : null

  // If nuxt generate or already authenticated, pass this middleware
  if ((import.meta.server && !event) || store.getters['auth/isAuthenticated']) {
    return
  }

  // Only the cookie of a previous session signs the user in. Never take a token from
  // the query string: a link could then sign its visitor in to someone else's account.
  const refreshToken = await getTokenIfEnoughTimeLeft(nuxtApp)

  if (refreshToken) {
    try {
      await store.dispatch('auth/refresh', refreshToken)
    } catch (error) {
      if (error.response?.status === 401) {
        return nuxtApp.runWithContext(() =>
          navigateTo({ name: 'login' }, { external: true })
        ) // force browser 302 redirect to get rid of the jwt cookie in the request headers
      }
    }
  }
})
