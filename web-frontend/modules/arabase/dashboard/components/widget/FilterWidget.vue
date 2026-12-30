<template>
  <div class="widget-filter" :class="{ 'widget-filter--active': isActive }">
    <div class="widget-filter__header widget__header">
      <h3 :id="labelId" class="widget-filter__label" :title="title">
        {{ title }}
      </h3>
      <HelpIcon
        v-if="widget.description"
        :tooltip="widget.description"
        class="widget-filter__help"
      />
      <span v-if="error" class="widget-filter__error" role="alert">{{
        error
      }}</span>
      <button
        v-if="isActive || error"
        type="button"
        class="widget-filter__clear"
        :title="$t('filterWidget.clear')"
        :aria-label="$t('filterWidget.clearNamed', { name: title })"
        @click="clear"
      >
        <i class="iconoir-cancel"></i>
      </button>
    </div>

    <div
      class="widget-filter__control"
      :class="{ 'widget-filter__control--range': isRange }"
      :title="offReason"
      role="group"
      :aria-labelledby="labelId"
    >
      <p v-if="!isLinked && isEditMode" class="widget-filter__hint">
        {{ $t('filterWidget.linkHint') }}
      </p>
      <Dropdown
        v-else-if="widget.filter_type === 'choice'"
        :key="`choice-${isMultiple}`"
        class="widget-filter__dropdown"
        :model-value="isMultiple ? value || [] : value ? value[0] : null"
        :multiple="isMultiple"
        :show-search="options.length > 8"
        :placeholder="$t('filterWidget.all')"
        :disabled="!isLinked"
        fixed-items
        @update:model-value="pickChoice"
      >
        <DropdownItem
          v-for="option in options"
          :key="option.value"
          :name="option.name"
          :value="option.value"
        >
          <span
            v-if="option.color"
            class="widget-filter__dot"
            :class="`background-color--${option.color}`"
          ></span>
          <span class="select__item-name-text" :title="option.name">{{
            option.name
          }}</span>
        </DropdownItem>
      </Dropdown>
      <template v-else>
        <template v-for="(part, index) in parts" :key="part">
          <span v-if="index > 0" class="widget-filter__dash" aria-hidden="true"
            >–</span
          >
          <FilterDayInput
            v-if="widget.filter_type === 'date'"
            :model-value="draft[part]"
            :date-format="widget.date_format"
            :label="partLabel(part)"
            :disabled="!isLinked"
            :error="!!error"
            @update:model-value="setDraft(part, $event)"
          />
          <FormInput
            v-else
            :model-value="draft[part]"
            :placeholder="placeholder(part)"
            :aria-label="partLabel(part)"
            :disabled="!isLinked"
            :error="!!error"
            @update:model-value="setDraft(part, $event, 500)"
            @keyup.enter="commit"
            @blur="commit"
          />
        </template>
      </template>
    </div>
  </div>
</template>

<script>
import debounce from 'lodash/debounce'
import isEqual from 'lodash/isEqual'
import FilterDayInput from '@jadawel/modules/arabase/dashboard/components/widget/FilterDayInput'
import {
  affectedWidgetIds,
  isRange,
  linkedWidgetIds,
  parseNumber,
  usableValue,
} from '@jadawel/modules/arabase/dashboard/filters'

/**
 * A filter as the viewer uses it: its label, a control for its type and a button that
 * clears it. What is picked goes to the store, which reloads the linked widgets, and
 * through the toolbar to the page's address; nothing is saved for other viewers.
 *
 * A text or number is a draft until the typing pauses. A draft that cannot be read
 * is marked and not used, so the widgets keep showing the last value that could.
 */
export default {
  name: 'FilterWidget',
  components: { FilterDayInput },
  props: {
    dashboard: { type: Object, required: true },
    widget: { type: Object, required: true },
    storePrefix: { type: String, required: false, default: '' },
    loading: { type: Boolean, required: false, default: false },
  },
  emits: ['delete-widget'],
  data() {
    return { draft: {}, error: null }
  },
  computed: {
    title() {
      return this.widget.title || this.$t('filterWidget.name')
    },
    labelId() {
      return `widget-filter-${this.widget.id}`
    },
    isEditMode() {
      return this.$store.getters[
        `${this.storePrefix}dashboardApplication/isEditMode`
      ]
    },
    value() {
      const values =
        this.$store.getters[
          `${this.storePrefix}dashboardApplication/getFilterValues`
        ]
      return values[this.widget.id] ?? null
    },
    isActive() {
      return this.value !== null
    },
    isLinked() {
      return linkedWidgetIds(this.widget).length > 0
    },
    /** Why the control is off, or null while it can be used. */
    offReason() {
      if (this.isLinked) {
        return null
      }
      return affectedWidgetIds(this.widget).length > 0
        ? this.$t('filterWidget.unavailable')
        : this.$t('filterWidget.notLinked')
    },
    isMultiple() {
      return this.widget.operator !== 'is'
    },
    isRange() {
      return isRange(this.widget)
    },
    parts() {
      return this.isRange ? ['from', 'to'] : ['value']
    },
    options() {
      return (this.widget.link_state?.options || []).map((option) => ({
        ...option,
        name: option.boolean
          ? this.$t(`filterWidget.boolean.${option.value}`)
          : option.value,
      }))
    },
    /** Everything a draft depends on besides what is typed. */
    source() {
      return {
        value: this.value,
        type: this.widget.filter_type,
        operator: this.widget.operator,
      }
    },
  },
  watch: {
    source: {
      handler(source, previous) {
        const changedKind =
          source.type !== previous?.type ||
          source.operator !== previous?.operator
        // What was typed stays as it was typed ("1,000") while it means the value.
        if (changedKind || !isEqual(this.readDraft(), source.value)) {
          this.resetDraft()
        }
      },
      immediate: true,
    },
  },
  created() {
    this.commitSoon = debounce(() => this.commit(), 500)
  },
  beforeUnmount() {
    this.commitSoon.cancel()
  },
  methods: {
    partLabel(part) {
      return part === 'value' ? this.title : this.$t(`filterWidget.${part}`)
    },
    placeholder(part) {
      if (part !== 'value') {
        return this.$t(`filterWidget.${part}`)
      }
      return this.$t(
        `filterWidget.placeholder.${
          this.widget.filter_type === 'text' ? 'text' : this.widget.operator
        }`
      )
    },
    resetDraft() {
      const value = this.value
      this.error = null
      if (this.isRange) {
        this.draft = { from: value?.from ?? null, to: value?.to ?? null }
      } else {
        this.draft = { value: typeof value === 'string' ? value : null }
      }
    },
    /** The draft as a value, or undefined when it cannot be read. */
    readDraft() {
      const read = (part) =>
        this.widget.filter_type === 'number'
          ? parseNumber(this.draft[part])
          : this.draft[part]
      if (!this.isRange) {
        const value = read('value')
        return value === undefined ? undefined : usableValue(this.widget, value)
      }
      const range = { from: read('from'), to: read('to') }
      if (range.from === undefined || range.to === undefined) {
        return undefined
      }
      const isEmpty = range.from === null && range.to === null
      return usableValue(this.widget, range) ?? (isEmpty ? null : undefined)
    },
    setDraft(part, value, wait = 0) {
      this.draft = { ...this.draft, [part]: value }
      if (wait) {
        this.commitSoon()
      } else {
        this.commit()
      }
    },
    commit() {
      this.commitSoon.cancel()
      const value = this.readDraft()
      if (value === undefined) {
        const unread = this.parts.some((part) =>
          this.widget.filter_type === 'number'
            ? parseNumber(this.draft[part]) === undefined
            : this.draft[part] === undefined
        )
        this.error = this.$t(
          unread
            ? `filterWidget.errors.${this.widget.filter_type}`
            : 'filterWidget.errors.order'
        )
        return
      }
      this.error = null
      this.setValue(value)
    },
    pickChoice(choice) {
      this.setValue(this.isMultiple ? choice : [choice])
    },
    setValue(value) {
      if (isEqual(value, this.value)) {
        return
      }
      this.$store.dispatch(
        `${this.storePrefix}dashboardApplication/setFilterValue`,
        { widgetId: this.widget.id, value }
      )
    },
    clear() {
      this.commitSoon.cancel()
      this.setValue(null)
      this.$nextTick(() => this.resetDraft())
    },
  },
}
</script>
