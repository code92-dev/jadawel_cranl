<template>
  <Modal ref="modal" small>
    <h2 class="box__title">{{ $t('guestRoleChangeModal.title') }}</h2>
    <p>
      {{
        $t('guestRoleChangeModal.access', {
          name: guest.name || guest.email,
          role: role.name,
          workspaceName: workspace.name,
        })
      }}
    </p>
    <p>{{ $t('guestRoleChangeModal.noWayBack') }}</p>
    <div class="actions">
      <ul class="action__links">
        <li>
          <a @click.prevent="hide()">{{ $t('action.cancel') }}</a>
        </li>
      </ul>
      <Button type="danger" @click.prevent="confirm()">
        {{ $t('guestRoleChangeModal.confirm') }}
      </Button>
    </div>
  </Modal>
</template>

<script>
import modal from '@jadawel/modules/core/mixins/modal'

/**
 * A guest sees the tables they were given. Any other role opens the whole
 * workspace, and there is no way to make somebody a guest again but to invite them.
 */
export default {
  name: 'GuestRoleChangeModal',
  mixins: [modal],
  props: {
    workspace: {
      type: Object,
      required: true,
    },
  },
  emits: ['confirm'],
  data() {
    return { guest: {}, role: {} }
  },
  methods: {
    ask(guest, role) {
      this.guest = guest
      this.role = role
      this.show()
    },
    confirm() {
      this.$emit('confirm', { uid: this.role.uid, subject: this.guest })
      this.hide()
    },
  },
}
</script>
