<template>
  <div v-if="bar && needsAttention" class="page-app-approval" role="status">
    <i class="page-app-approval__icon iconoir-shield-alert"></i>
    <span class="page-app-approval__text">
      {{ $t(`pageAppApproval.status.${approval.status}`) }}
    </span>
    <Button type="secondary" size="small" @click="show">
      {{ $t('pageAppApproval.review') }}
    </Button>
  </div>
  <Modal ref="modal">
    <div class="page-app-approval__dialog">
      <template v-if="approval">
        <h2 class="box__title">{{ $t('pageAppApproval.title') }}</h2>
        <p class="page-app-approval__status">
          {{ $t(`pageAppApproval.status.${approval.status}`) }}
        </p>
        <ul class="page-app-approval__tables">
          <li
            v-for="table in approval.tables"
            :key="table.key"
            class="page-app-approval__table"
          >
            <p class="page-app-approval__sentence">
              {{ sentence(table) }}
              <Badge v-if="!approval.is_new && table.is_new" color="yellow">
                {{ $t('pageAppApproval.new') }}
              </Badge>
            </p>
            <p v-if="newRights(table)" class="page-app-approval__new">
              {{
                $t('pageAppApproval.newRights', { rights: newRights(table) })
              }}
            </p>
            <p v-if="table.fields.length" class="page-app-approval__fields">
              {{
                $t('pageAppApproval.fields', {
                  fields: list(table.fields.map((field) => field.name)),
                })
              }}
            </p>
            <p v-if="newFields(table)" class="page-app-approval__new">
              {{
                $t('pageAppApproval.newFields', { fields: newFields(table) })
              }}
            </p>
            <p v-if="table.protected_fields" class="page-app-approval__fields">
              {{
                $t('pageAppApproval.protectedFields', {
                  count: table.protected_fields,
                })
              }}
            </p>
            <p v-if="table.missing" class="page-app-approval__missing">
              {{ $t('pageAppApproval.missingRights') }}
            </p>
          </li>
        </ul>
        <p class="page-app-approval__note">
          {{ $t('pageAppApproval.limits') }}
        </p>
        <p class="page-app-approval__note">{{ history }}</p>
        <Alert v-if="canApprove" type="warning">
          <template #title>{{ $t('pageAppApproval.trustTitle') }}</template>
          <p>{{ $t('pageAppApproval.trust') }}</p>
        </Alert>
        <Alert v-if="approval.external_resources" type="warning">
          <template #title>{{ $t('pageAppApproval.externalTitle') }}</template>
          <p>{{ $t('pageAppApproval.external') }}</p>
        </Alert>
        <Alert v-if="isChanged" type="error">
          <template #title>{{ $t('pageAppApproval.notApproved') }}</template>
          <p>{{ $t('pageAppApproval.problems.changed') }}</p>
          <Button
            type="secondary"
            size="small"
            data-test-id="recheck-page-app"
            @click="recheck"
          >
            {{ $t('pageAppApproval.recheck') }}
          </Button>
        </Alert>
        <Alert v-else-if="problem" type="error">
          <template #title>{{ $t('pageAppApproval.notApproved') }}</template>
          <p>{{ $t(`pageAppApproval.problems.${problem}`) }}</p>
        </Alert>
        <div class="page-app-approval__actions">
          <Button
            v-if="approval.can_withdraw"
            type="danger"
            :disabled="saving"
            data-test-id="withdraw-page-app"
            @click="run('withdraw')"
          >
            {{ $t('pageAppApproval.withdraw') }}
          </Button>
          <Button
            v-if="canApprove"
            type="primary"
            :disabled="saving || isStale || isChanged"
            :loading="saving"
            data-test-id="approve-page-app"
            @click="run('approve')"
          >
            {{ $t('pageAppApproval.approve') }}
          </Button>
        </div>
      </template>
      <p v-else-if="app === false" class="page-app-approval__status">
        {{ $t('pageApp.reasons.offline') }}
      </p>
      <div v-else class="loading"></div>
    </div>
  </Modal>
</template>

<script>
import modal from '@jadawel/modules/core/mixins/modal'
import PageAppService from '@jadawel/modules/arabase/views/services/pageApp'
import { notifyIf } from '@jadawel/modules/core/utils/error'

const WAITING = [
  'waiting',
  'approver_gone',
  'document_changed',
  'asks_for_more',
]

/**
 * What an interactive page asks to do, in plain words, for a person to approve or
 * take back. Assistants can only ask; this is the one place that says yes, and it
 * says yes to exactly what it shows: a digest of the tables, fields, rights and
 * document goes with it, and the server refuses when any has changed since.
 */
export default {
  name: 'PageAppApprovalPanel',
  mixins: [modal],
  props: {
    view: { type: Object, required: true },
    storePrefix: { type: String, required: true },
    // The strip above the page; without it only the screen, for the header's link.
    bar: { type: Boolean, required: false, default: false },
  },
  data() {
    // `shownDigest` names what the person was shown when the screen opened.
    return { saving: false, problem: null, shownDigest: null }
  },
  computed: {
    storeKey() {
      return this.storePrefix + 'view/html_page/'
    },
    app() {
      return this.$store.getters[this.storeKey + 'getAppViewId'] ===
        this.view.id
        ? this.$store.getters[this.storeKey + 'getApp']
        : null
    },
    approval() {
      return this.app?.approval || null
    },
    needsAttention() {
      return WAITING.includes(this.approval?.status)
    },
    hasNewFields() {
      return this.approval.tables.some((table) => this.newFields(table))
    },
    canApprove() {
      return (
        this.approval.can_approve && (this.needsAttention || this.hasNewFields)
      )
    },
    /** This window still shows an older document than the one to approve. */
    isStale() {
      return this.app.content_digest !== this.view.page_app?.content_digest
    },
    /** A live update replaced what the person was reading. */
    isChanged() {
      return this.shownDigest !== this.approval.request_digest
    },
    history() {
      const { requested_via: via, approved_by: approvedBy } = this.approval
      const parts = [
        this.$t(`pageAppApproval.requested.${via}`, {
          name:
            this.approval.requested_by || this.$t('pageAppApproval.someone'),
          date: this.day(this.approval.requested_at),
        }),
      ]
      if (approvedBy) {
        parts.push(
          this.$t('pageAppApproval.approvedBy', {
            name: approvedBy,
            date: this.day(this.approval.approved_at),
          })
        )
      }
      return parts.join(' ')
    },
  },
  methods: {
    show(...args) {
      this.recheck()
      modal.methods.show.call(this, ...args)
    },
    /** From here on the person looks at what is there now. */
    async recheck() {
      this.shownDigest = this.approval?.request_digest ?? null
      this.problem = null
      if (this.approval && this.isStale) {
        await this.reload()
        this.problem = this.approval && this.isStale ? 'stale' : null
      }
    },
    /**
     * Load the page itself and then what it asks for. Live updates normally do
     * this, but one may be late or lost, and the person must always be able to go
     * on without reloading the window.
     */
    async reload() {
      try {
        await this.$store.dispatch('view/refreshViewAndDefaultValues', {
          view: this.view,
        })
        await this.$store.dispatch(this.storeKey + 'fetchApp', {
          viewId: this.view.id,
          contentDigest: this.view.page_app?.content_digest,
        })
      } catch (error) {
        notifyIf(error, 'view')
      }
    },
    list(items) {
      return new Intl.ListFormat(this.$i18n.locale, {
        type: 'conjunction',
      }).format(items)
    },
    day(value) {
      // Western digits in every language, as everywhere in Jadawel.
      return new Intl.DateTimeFormat(
        `${this.$i18n.locale}-u-nu-latn-ca-gregory`,
        {
          dateStyle: 'medium',
        }
      ).format(new Date(value))
    },
    rights(items) {
      return this.list(
        items.map((item) => this.$t(`pageAppApproval.rights.${item.right}`))
      )
    },
    sentence(table) {
      return this.$t('pageAppApproval.sentence', {
        rights: this.rights(table.rights),
        table: table.name || this.$t('pageAppApproval.unknownTable'),
      })
    },
    /** Only what changed: with a first request everything is new. */
    newRights(table) {
      const added = table.rights.filter((item) => item.is_new)
      return this.approval.is_new || table.is_new || !added.length
        ? ''
        : this.rights(added)
    },
    newFields(table) {
      const added = table.fields.filter((field) => field.is_new)
      return this.approval.is_new || table.is_new || !added.length
        ? ''
        : this.list(added.map((field) => field.name))
    },
    async run(action) {
      if (!this.approval || (action === 'approve' && this.isChanged)) {
        return
      }
      this.saving = true
      this.problem = null
      const service = PageAppService(this.$client)
      const viewId = this.view.id
      try {
        const { data } = await (action === 'approve'
          ? service.approve(viewId, {
              requestDigest: this.shownDigest,
            })
          : service.withdraw(viewId))
        await this.$store.dispatch(this.storeKey + 'setApp', {
          viewId,
          app: data,
        })
        if (action === 'approve') {
          this.hide()
        }
      } catch (error) {
        const reason = error.response?.data?.detail
        if (['changed', 'missing_rights', 'impersonated'].includes(reason)) {
          error.handler?.handled()
          // Show what is there now; the person decides again.
          await this.reload()
          this.problem = reason
        } else {
          notifyIf(error, 'view')
        }
      } finally {
        this.saving = false
      }
    },
  },
}
</script>
