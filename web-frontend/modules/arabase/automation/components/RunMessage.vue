<template>
  <div class="run-message" dir="auto">{{ text }}</div>
</template>

<script>
import { runMessage } from '@jadawel/modules/arabase/automation/runMessage'

/**
 * What went wrong in a run or in one of its steps. It can be a text in another language
 * than the page, so it has the direction of its own first word.
 */
export default {
  name: 'RunMessage',
  props: {
    /** A run or a step of the history. */
    history: {
      type: Object,
      required: true,
    },
  },
  computed: {
    text() {
      return runMessage(this, this.history)
    },
  },
}
</script>
