import PublishedBuilderService from '@jadawel/modules/builder/services/publishedBuilder'

const state = () => ({})

const mutations = {}

const actions = {
  async fetchById({ dispatch }, { builderId }) {
    // The store's own client. The current app of Nuxt can be the one of another visitor
    // on the server, once something earlier in the request was awaited.
    const { $client } = this
    const { data } = await PublishedBuilderService($client).fetchById(builderId)

    return await dispatch('application/forceCreate', data, { root: true })
  },

  async fetchByDomain({ dispatch }, { domain }) {
    const { $registry, $i18n, $client, $config } = this
    const { data } =
      await PublishedBuilderService($client).fetchByDomain(domain)

    return await dispatch('application/forceCreate', data, { root: true })
  },
}

const getters = {}

export default {
  namespaced: true,
  state,
  getters,
  actions,
  mutations,
}
