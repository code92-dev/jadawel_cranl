<template>
  <div class="mcp-tool-picker">
    <div class="mcp-tool-picker__head">
      <span class="mcp-tool-picker__label">{{
        $t('mcpToolPicker.title')
      }}</span>
      <span class="mcp-tool-picker__presets">
        <ButtonText
          tag="button"
          type="primary"
          size="small"
          data-test="mcp-tools-read-only"
          @click.prevent="select(readOnlyNames)"
          >{{ $t('mcpToolPicker.readOnly') }}</ButtonText
        >
        <ButtonText
          tag="button"
          type="primary"
          size="small"
          data-test="mcp-tools-all"
          @click.prevent="select(tools.map((tool) => tool.name))"
          >{{ $t('mcpToolPicker.everything') }}</ButtonText
        >
        <ButtonText
          tag="button"
          type="primary"
          size="small"
          data-test="mcp-tools-none"
          @click.prevent="select([])"
          >{{ $t('mcpToolPicker.nothing') }}</ButtonText
        >
      </span>
    </div>
    <p v-if="!groups.length" class="mcp-tool-picker__empty">
      {{ $t('mcpToolPicker.noTools') }}
    </p>
    <div v-else class="mcp-tool-picker__list">
      <div
        v-for="group in groups"
        :key="group.type"
        class="mcp-tool-picker__group"
        :data-test="`mcp-tools-group-${group.type}`"
      >
        <div class="mcp-tool-picker__group-title">
          <Checkbox
            :model-value="chosenIn(group) === group.tools.length"
            :indeterminate="
              chosenIn(group) > 0 && chosenIn(group) < group.tools.length
            "
            :data-test="`mcp-tools-group-toggle-${group.type}`"
            @update:model-value="
              toggle(
                group.tools.map((tool) => tool.name),
                $event
              )
            "
          >
            {{ groupTitle(group.type) }}
          </Checkbox>
        </div>
        <div
          v-for="tool in group.tools"
          :key="tool.name"
          class="mcp-tool-picker__tool"
        >
          <Checkbox
            class="mcp-tool-picker__tool-checkbox"
            :model-value="chosen.has(tool.name)"
            :data-test="`mcp-tool-${tool.name}`"
            @update:model-value="toggle([tool.name], $event)"
          >
            {{ toolTitle(tool) }}
          </Checkbox>
          <Badge
            v-if="tool.destructive"
            :color="tool.group === 'database_delete' ? 'red' : 'yellow'"
            size="small"
            :data-test="`mcp-tool-badge-${tool.name}`"
            >{{
              tool.group === 'database_delete'
                ? $t('mcpToolPicker.deletes')
                : $t('mcpToolPicker.overwrites')
            }}</Badge
          >
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import {
  allowedToolNames,
  groupTools,
  readOnlyToolNames,
} from '@jadawel/modules/arabase/mcp/tools'

/** Chooses what an assistant may do, tool by tool. */
export default {
  name: 'McpToolPicker',
  props: {
    /** The names of the chosen tools. */
    modelValue: { type: Array, required: true },
    /** Every tool that can be chosen, see `mcp/tools.js`. */
    tools: { type: Array, required: true },
  },
  emits: ['update:modelValue'],
  computed: {
    groups() {
      return groupTools(this.tools)
    },
    readOnlyNames() {
      return readOnlyToolNames(this.tools)
    },
    chosen() {
      return new Set(this.modelValue)
    },
  },
  methods: {
    chosenIn(group) {
      return group.tools.filter((tool) => this.chosen.has(tool.name)).length
    },
    /** A group or tool without a translation keeps the name the API gives it. */
    groupTitle(type) {
      const key = `mcpToolPicker.groups.${type}`
      return this.$te(key) ? this.$t(key) : type
    },
    toolTitle(tool) {
      const key = `mcpToolPicker.names.${tool.name}`
      return this.$te(key) ? this.$t(key) : tool.title
    },
    select(names) {
      this.$emit('update:modelValue', allowedToolNames(this.tools, names))
    },
    toggle(names, on) {
      const next = new Set(this.modelValue)
      for (const name of names) {
        if (on) next.add(name)
        else next.delete(name)
      }
      this.select(next)
    },
  },
}
</script>
