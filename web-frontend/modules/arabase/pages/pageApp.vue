<template>
  <div class="page-app-screen">
    <Toasts></Toasts>
    <!--
      Jadawel's own, above anything the page draws: under this address a page could
      otherwise pass for Jadawel itself and ask for a password. Labib's window shows
      no address and writes the page's name itself.
    -->
    <header v-if="!inLabib" class="page-app-screen__bar">
      <BrandLogo></BrandLogo>
      <span class="page-app-screen__name">{{ view.name }}</span>
    </header>
    <p v-if="needsApproval" class="page-app-screen__notice" role="status">
      {{ $t('pageAppApproval.openToApprove') }}
      <nuxt-link
        :to="tableRoute"
        :target="inLabib ? '_blank' : undefined"
        class="page-app-screen__link"
      >
        {{ $t('pageAppApproval.openInJadawel') }}
      </nuxt-link>
    </p>
    <HtmlPageView
      class="page-app-screen__page"
      :database="database"
      :table="table"
      :view="view"
      :fields="fields"
      :read-only="false"
      :full-screen="true"
      :in-labib="inLabib"
      store-prefix="page/"
    ></HtmlPageView>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { createError, useAsyncData, useNuxtApp } from '#app'
import { useHead } from '#imports'

import BrandLogo from '@jadawel/modules/core/components/BrandLogo'
import Toasts from '@jadawel/modules/core/components/toasts/Toasts'
import { isInLabib } from '@jadawel/modules/arabase/labib/inside'
import HtmlPageView from '@jadawel/modules/arabase/views/components/HtmlPageView'
import { followPage } from '@jadawel/modules/arabase/views/utils/livePage'
import { pageRouteQuery } from '@jadawel/modules/arabase/views/utils/pageRoute'
import { HtmlPageViewType } from '@jadawel/modules/arabase/views/viewTypes'
import FieldService from '@jadawel/modules/database/services/field'
import ViewService from '@jadawel/modules/database/services/view'

/**
 * A page on an address of its own, without Jadawel's menus, for people with an
 * account. Not the public link: this one needs a sign-in, and shows only what that
 * person may see. Who may not open the page gets the same answer as for one that
 * does not exist.
 */
definePageMeta({
  middleware: ['settings', 'authenticated', 'workspacesAndApplications'],
})

const route = useRoute()
const nuxtApp = useNuxtApp()
const { $client, $realtime, $registry, $store } = nuxtApp
const inLabib = isInLabib()

const { data, error } = await useAsyncData(
  `arabase-page-app-${route.params.viewId}`,
  async () => {
    const notFound = () => createError({ statusCode: 404, fatal: true })
    let view
    let fields
    try {
      view = (await ViewService($client).get(route.params.viewId)).data
      fields = (await FieldService($client).fetchAll(view.table_id)).data
    } catch (e) {
      if (!e.response) {
        throw e
      }
      e.handler?.handled()
      throw notFound()
    }
    const database = $store.getters['application/get'](view.table.database_id)
    if (view.type !== HtmlPageViewType.getType() || !database) {
      throw notFound()
    }
    await $registry
      .get('view', view.type)
      .fetch({ store: $store, app: nuxtApp }, database, view, fields, 'page/')
    return { view, fields, databaseId: database.id }
  }
)

if (error.value) {
  throw error.value
}

const view = computed(() => data.value.view)
const fields = computed(() => data.value.fields)
const table = computed(() => view.value.table)
const database = computed(() =>
  $store.getters['application/get'](data.value.databaseId)
)
const needsApproval = computed(() =>
  ['waiting', 'approver_gone', 'document_changed', 'asks_for_more'].includes(
    $store.getters['page/view/html_page/getApp']?.approval?.status
  )
)
const tableRoute = computed(() => ({
  name: 'database-table',
  params: {
    databaseId: data.value.databaseId,
    tableId: view.value.table_id,
    viewId: view.value.id,
  },
  query: pageRouteQuery(route.query),
}))

useHead(() => ({ title: view.value.name }))

async function loadFeed() {
  try {
    await $registry
      .get('view', view.value.type)
      .fetch(
        { store: $store, app: nuxtApp },
        database.value,
        view.value,
        fields.value,
        'page/'
      )
  } catch (e) {
    // What is shown stays; the next change or a reload brings the rest.
    e.handler?.handled()
  }
}

async function loadFields() {
  try {
    const answer = await FieldService($client).fetchAll(view.value.table_id)
    data.value = { ...data.value, fields: answer.data }
  } catch (e) {
    e.handler?.handled()
  }
  await loadFeed()
}

let stopFollowing = null

onMounted(() => {
  stopFollowing = followPage(
    $realtime,
    { viewId: view.value.id, tableId: view.value.table_id },
    {
      view: (values) => {
        // The HTML, its policy and its digest come together, as they must be shown.
        data.value = { ...data.value, view: { ...view.value, ...values } }
      },
      fields: loadFields,
      rows: loadFeed,
    }
  )
})

onBeforeUnmount(() => {
  stopFollowing?.()
  $store.dispatch('page/view/html_page/reset')
})
</script>
