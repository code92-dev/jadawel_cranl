<template>
  <ul v-if="!tableLoading" class="header__filter header__filter--full-width">
    <li class="header__filter-item">
      <a class="header__filter-link" @click="refresh">
        <i class="header__filter-icon iconoir-refresh-double"></i>
        <span class="header__filter-name">{{
          $t('htmlPageViewHeader.refresh')
        }}</span>
      </a>
    </li>
    <li class="header__filter-item">
      <a class="header__filter-link" @click="$refs.sourceModal.show()">
        <i class="header__filter-icon iconoir-code"></i>
        <span class="header__filter-name">{{
          $t('htmlPageViewHeader.source')
        }}</span>
      </a>
      <HtmlPageSourceModal
        ref="sourceModal"
        :view="view"
        :read-only="sourceReadOnly"
        @save="updateHtml"
      ></HtmlPageSourceModal>
    </li>
    <li class="header__filter-item">
      <a
        ref="settingsLink"
        class="header__filter-link"
        @click="
          $refs.settingsContext.toggle($refs.settingsLink, 'bottom', 'left', 4)
        "
      >
        <i class="header__filter-icon iconoir-settings"></i>
        <span class="header__filter-name">{{
          $t('htmlPageViewHeader.settings')
        }}</span>
      </a>
      <HtmlPageSettingsContext
        ref="settingsContext"
        :view="view"
        :read-only="sourceReadOnly"
        @update="updateSettings"
      ></HtmlPageSettingsContext>
    </li>
    <li v-if="approval" class="header__filter-item">
      <a class="header__filter-link" @click="$refs.appPanel.show()">
        <i class="header__filter-icon iconoir-shield-check"></i>
        <span class="header__filter-name">{{
          $t('htmlPageViewHeader.permissions')
        }}</span>
      </a>
    </li>
    <li v-if="view.html" class="header__filter-item">
      <a
        class="header__filter-link"
        :href="fullScreenUrl"
        target="_blank"
        rel="noopener"
      >
        <i class="header__filter-icon iconoir-expand"></i>
        <span class="header__filter-name">{{
          $t('htmlPageViewHeader.fullScreen')
        }}</span>
      </a>
    </li>
    <li v-if="truncated" class="header__filter-item">
      <span class="html-page-view__truncated">
        {{ $t('htmlPageViewHeader.truncated', { count, limit: rowLimit }) }}
      </span>
    </li>
  </ul>
  <PageAppApprovalPanel
    ref="appPanel"
    :view="view"
    :store-prefix="storePrefix"
  ></PageAppApprovalPanel>
</template>

<script>
import { mapState } from 'vuex'

import { submitSourceEditAsDraft } from '@jadawel/modules/arabase/mcp/artifactDrafts'
import { pageRouteQuery } from '@jadawel/modules/arabase/views/utils/pageRoute'
import { notifyIf } from '@jadawel/modules/core/utils/error'
import HtmlPageSettingsContext from '@jadawel/modules/arabase/views/components/HtmlPageSettingsContext'
import HtmlPageSourceModal from '@jadawel/modules/arabase/views/components/HtmlPageSourceModal'
import PageAppApprovalPanel from '@jadawel/modules/arabase/views/components/PageAppApprovalPanel'

export default {
  name: 'HtmlPageViewHeader',
  components: {
    HtmlPageSettingsContext,
    HtmlPageSourceModal,
    PageAppApprovalPanel,
  },
  props: {
    database: { type: Object, required: true },
    table: { type: Object, required: true },
    view: { type: Object, required: true },
    fields: { type: Array, required: true },
    readOnly: { type: Boolean, required: true },
    storePrefix: { type: String, required: true },
  },
  emits: ['refresh'],
  computed: {
    ...mapState({
      tableLoading: (state) => state.table.loading,
    }),
    count() {
      return this.$store.getters[this.storePrefix + 'view/html_page/getCount']
    },
    rowLimit() {
      return this.$store.getters[
        this.storePrefix + 'view/html_page/getRowLimit'
      ]
    },
    truncated() {
      return this.$store.getters[
        this.storePrefix + 'view/html_page/getTruncated'
      ]
    },
    /** Only for a person who may decide about the page. */
    approval() {
      const store = this.storePrefix + 'view/html_page/'
      return this.$store.getters[store + 'getAppViewId'] === this.view.id
        ? this.$store.getters[store + 'getApp']?.approval
        : null
    },
    /** The same screen of the page, on its own address. */
    fullScreenUrl() {
      return this.$router.resolve({
        name: 'arabase-page-app',
        params: { viewId: this.view.id },
        query: pageRouteQuery(this.$route.query),
      }).href
    },
    canUpdate() {
      return this.$hasPermission(
        'database.table.view.update',
        this.view,
        this.database.workspace.id
      )
    },
    sourceReadOnly() {
      return this.readOnly || !this.canUpdate
    },
  },
  methods: {
    refresh() {
      this.$emit('refresh')
    },
    updateHtml(html) {
      this.update({ html })
    },
    updateSettings(values) {
      this.update(values)
    },
    async update(values) {
      try {
        if (
          values.html !== undefined &&
          (await submitSourceEditAsDraft(this.$client, this.view, values))
        ) {
          return
        }
        await this.$store.dispatch('view/update', {
          view: this.view,
          values,
          readOnly: this.readOnly,
          // The document, its policy and its digest only ever change together,
          // with the server's answer. New HTML next to the digest of the approved
          // one would run with an approval that was never given to it.
          optimisticUpdate: false,
        })
      } catch (error) {
        notifyIf(error, 'view')
      }
    },
  },
}
</script>
