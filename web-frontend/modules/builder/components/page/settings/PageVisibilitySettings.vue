<template>
  <div>
    <h2 class="box__title">{{ $t('pageVisibilitySettings.title') }}</h2>

    <ReadOnlyForm :read-only="!canUpdate">
      <PageVisibilityForm
        :default-values="currentPage"
        @values-changed="updatePageVisibility"
      />
    </ReadOnlyForm>
  </div>
</template>

<script>
import error from '@jadawel/modules/core/mixins/error'
import PageVisibilityForm from '@jadawel/modules/builder/components/page/settings/PageVisibilityForm'
import ReadOnlyForm from '@jadawel/modules/core/components/ReadOnlyForm'
import { mapActions } from 'vuex'

export default {
  name: 'PageVisibilitySettings',
  components: { PageVisibilityForm, ReadOnlyForm },
  mixins: [error],
  inject: ['builder', 'currentPage', 'workspace'],
  data() {
    return {}
  },
  computed: {
    canUpdate() {
      return this.$hasPermission(
        'builder.page.update',
        this.currentPage,
        this.workspace.id
      )
    },
  },
  methods: {
    ...mapActions({ actionUpdatePage: 'page/update' }),
    async updatePageVisibility(values) {
      if (!this.canUpdate) {
        return
      }
      this.hideError()
      try {
        await this.actionUpdatePage({
          builder: this.builder,
          page: this.currentPage,
          values,
        })
      } catch (error) {
        this.handleError(error)
      }
    },
  },
}
</script>
