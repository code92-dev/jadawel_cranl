<template>
  <header class="layout__col-2-1 header header--space-between">
    <PageHeaderMenuItems />
    <DeviceSelector
      :device-type-selected="deviceTypeSelected"
      @selected="actionSetDeviceTypeSelected"
    />
    <span v-if="isReadOnly" class="header__switch-container">
      <ReadOnlyBadge />
    </span>
    <PageActions />
  </header>
</template>

<script>
import DeviceSelector from '@jadawel/modules/builder/components/page/header/DeviceSelector'
import PageHeaderMenuItems from '@jadawel/modules/builder/components/page/header/PageHeaderMenuItems'
import PageActions from '@jadawel/modules/builder/components/page/header/PageActions'
import ReadOnlyBadge from '@jadawel/modules/arabase/components/ReadOnlyBadge'
import { isViewer } from '@jadawel/modules/arabase/viewerRole'
import { mapActions, mapGetters } from 'vuex'

export default {
  name: 'PageHeader',
  components: {
    PageHeaderMenuItems,
    DeviceSelector,
    PageActions,
    ReadOnlyBadge,
  },
  inject: ['workspace'],
  computed: {
    ...mapGetters({ deviceTypeSelected: 'page/getDeviceTypeSelected' }),
    isReadOnly() {
      return isViewer(this.workspace)
    },
    deviceTypes() {
      return Object.values(this.$registry.getOrderedList('device'))
    },
  },
  created() {
    if (this.deviceTypeSelected === null) {
      this.$store.dispatch(
        'page/setDeviceTypeSelected',
        this.deviceTypes[0].getType()
      )
    }
  },
  methods: {
    ...mapActions({
      actionSetDeviceTypeSelected: 'page/setDeviceTypeSelected',
    }),
  },
}
</script>
