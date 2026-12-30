<template>
  <VisibilityForm
    :key="elementRevision"
    ref="panelForm"
    :default-values="defaultValues"
    @values-changed="onChange($event)"
  />
</template>

<script>
import elementSidePanel from '@jadawel/modules/builder/mixins/elementSidePanel'
import VisibilityForm from '@jadawel/modules/builder/components/elements/components/forms/VisibilityForm'
export default {
  name: 'VisibilitySidePanel',
  components: { VisibilityForm },
  mixins: [elementSidePanel],
  data() {
    return {}
  },
}
</script>
