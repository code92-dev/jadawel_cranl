<template>
  <div class="filter-day">
    <FormInput
      :model-value="text"
      :placeholder="placeholder"
      :disabled="disabled"
      :error="error"
      :aria-label="label"
      icon-right="iconoir-calendar"
      @update:model-value="type"
      @keyup.enter="commit"
      @focus="open($event)"
      @blur="close"
    />
    <Context
      ref="context"
      :hide-on-click-outside="false"
      class="datepicker-context"
    >
      <client-only>
        <date-picker
          :inline="true"
          :monday-first="true"
          :use-utc="true"
          :model-value="pickerDate"
          :language="datePickerLanguage"
          :open-date="pickerDate || new Date()"
          class="datepicker"
          @update:model-value="pick"
        />
      </client-only>
    </Context>
  </div>
</template>

<script>
import moment from '@jadawel/modules/core/moment'
import { useDatePickerLanguage } from '@jadawel/modules/core/composables/useDatePickerLanguage'
import { parseDay } from '@jadawel/modules/arabase/dashboard/filters'
import {
  getDateHumanReadableFormat,
  getDateMomentFormat,
} from '@jadawel/modules/database/utils/date'

/**
 * One day of a date filter, typed or picked, written in the filter's date format.
 * Works with "YYYY-MM-DD" and null; emits undefined while the text is no day.
 */
export default {
  name: 'FilterDayInput',
  props: {
    modelValue: { type: String, required: false, default: null },
    dateFormat: { type: String, required: false, default: 'ISO' },
    label: { type: String, required: true },
    disabled: { type: Boolean, required: false, default: false },
    error: { type: Boolean, required: false, default: false },
  },
  emits: ['update:modelValue'],
  setup() {
    return useDatePickerLanguage()
  },
  data() {
    return { text: '' }
  },
  computed: {
    momentFormat() {
      return getDateMomentFormat(this.dateFormat)
    },
    placeholder() {
      return this.$t(
        `humanDateFormat.${getDateHumanReadableFormat(this.dateFormat)}`
      )
    },
    /** The picker reads the date's local parts, so the day is a local midnight. */
    pickerDate() {
      return this.modelValue
        ? moment(this.modelValue, 'YYYY-MM-DD').toDate()
        : null
    },
  },
  watch: {
    modelValue: {
      handler(value) {
        if (value !== undefined && value !== this.parse(this.text)) {
          this.text = this.format(value)
        }
      },
      immediate: true,
    },
    dateFormat() {
      this.text = this.format(this.modelValue)
    },
  },
  methods: {
    parse(text) {
      return parseDay(text, this.momentFormat)
    },
    format(day) {
      return day
        ? moment.utc(day, 'YYYY-MM-DD').locale('en').format(this.momentFormat)
        : ''
    },
    type(text) {
      this.text = text
      // Half a day is no mistake yet; it only counts when the input is left.
      const day = this.parse(text)
      if (day !== undefined) {
        this.$emit('update:modelValue', day)
      }
    },
    commit() {
      const day = this.parse(this.text)
      this.$emit('update:modelValue', day)
      if (day) {
        this.text = this.format(day)
      }
    },
    pick(date) {
      const day = date ? moment(date).locale('en').format('YYYY-MM-DD') : null
      this.text = this.format(day)
      this.$emit('update:modelValue', day)
    },
    open(event) {
      this.$refs.context.toggle(event.currentTarget, 'bottom', 'left', 4)
    },
    close() {
      this.$refs.context?.hide()
      this.commit()
    },
  },
}
</script>
