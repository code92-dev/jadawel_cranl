<template>
  <section class="html-page-onboarding__starter">
    <div class="html-page-onboarding__sanad-text">
      <h3 class="html-page-onboarding__step-title">
        <i class="iconoir-multiple-pages" aria-hidden="true"></i>
        {{ $t('htmlPageStarter.title') }}
      </h3>
      <p class="html-page-onboarding__sanad-hint">
        {{ $t('htmlPageStarter.hint') }}
      </p>
    </div>
    <Button
      type="secondary"
      icon="iconoir-plus"
      :loading="creating"
      :disabled="creating"
      @click="create"
    >
      {{ $t('htmlPageStarter.button') }}
    </Button>
  </section>
</template>

<script>
import { notifyIf } from '@jadawel/modules/core/utils/error'
import ViewService from '@jadawel/modules/database/services/view'
import PageStarterService from '@jadawel/modules/arabase/views/services/pageStarter'

/**
 * Fills an empty page with the customers and invoices app and makes its two
 * tables. The app can do nothing until a person approves what it asks for, on
 * the page's own approval screen.
 */
export default {
  name: 'HtmlPageStarter',
  props: {
    database: { type: Object, required: true },
    view: { type: Object, required: true },
  },
  data() {
    return { creating: false }
  },
  methods: {
    async create() {
      if (this.creating) {
        return
      }
      this.creating = true
      try {
        const { data: tables } = await PageStarterService(this.$client).create(
          this.view.id,
          this.$i18n.locale
        )
        for (const table of tables) {
          await this.$store.dispatch('table/forceUpsert', {
            database: this.database,
            data: table,
          })
        }
        // The page now holds the app, which takes the place of this panel.
        const { data: values } = await ViewService(this.$client).get(
          this.view.id
        )
        await this.$store.dispatch('view/forceUpdate', {
          view: this.view,
          values,
        })
      } catch (error) {
        notifyIf(error, 'view')
      } finally {
        this.creating = false
      }
    },
  },
}
</script>
