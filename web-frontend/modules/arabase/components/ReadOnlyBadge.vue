<template>
  <Badge
    v-tooltip="$t('readOnlyBadge.explanation')"
    color="neutral"
    rounded
    size="small"
    data-test="read-only-badge"
    >{{ $t('readOnlyBadge.label') }}</Badge
  >
</template>

<script>
/** Says why an editor shows everything and has nothing to change it with. */
export default {
  name: 'ReadOnlyBadge',
}
</script>
