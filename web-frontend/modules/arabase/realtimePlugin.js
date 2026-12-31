import { registerRealtimeEvents } from '@jadawel/modules/arabase/realtime'

export default defineNuxtPlugin({
  name: 'arabase-realtime',
  dependsOn: ['realtime'],
  setup(nuxtApp) {
    registerRealtimeEvents(nuxtApp.$realtime)
  },
})
