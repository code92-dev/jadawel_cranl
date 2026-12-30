<template>
  <form class="margin-bottom-2" @submit.prevent>
    <FormSection :title="$t('filterWidgetSettings.filter')">
      <FormGroup
        :label="$t('filterWidgetSettings.type')"
        class="margin-bottom-2"
        required
        small-label
      >
        <Dropdown
          :model-value="widget.filter_type"
          :show-search="false"
          @update:model-value="changeType"
        >
          <DropdownItem
            v-for="type in types"
            :key="type.value"
            :name="$t(`filterWidget.names.${type.value}`)"
            :value="type.value"
            :icon="type.icon"
          />
        </Dropdown>
      </FormGroup>
      <FormGroup
        :label="$t('filterWidgetSettings.operator')"
        class="margin-bottom-2"
        required
        small-label
      >
        <Dropdown
          :model-value="widget.operator"
          :show-search="false"
          @update:model-value="updateWidget({ operator: $event })"
        >
          <DropdownItem
            v-for="operator in operators"
            :key="operator"
            :name="$t(`filterWidgetSettings.operators.${operator}`)"
            :value="operator"
          />
        </Dropdown>
      </FormGroup>
      <FormGroup
        v-if="widget.filter_type === 'date'"
        :label="$t('filterWidgetSettings.dateFormat')"
        required
        small-label
      >
        <Dropdown
          :model-value="widget.date_format"
          :show-search="false"
          @update:model-value="updateWidget({ date_format: $event })"
        >
          <DropdownItem
            v-for="format in dateFormats"
            :key="format"
            :name="$t(`filterWidgetSettings.dateFormats.${format}`)"
            :value="format"
          />
        </Dropdown>
      </FormGroup>
    </FormSection>

    <FormSection :title="$t('filterWidgetSettings.widgets')">
      <p class="filter-links__note">
        {{ $t('filterWidgetSettings.widgetsHelp') }}
      </p>
      <p v-if="rows.length === 0" class="filter-links__note">
        {{ $t('filterWidgetSettings.noWidgets') }}
      </p>
      <FormGroup
        v-for="row in rows"
        :key="row.widget.id"
        :label="row.widget.title || row.typeName"
        :helper-text="row.tableName"
        :error="row.broken"
        class="margin-bottom-2"
        small-label
      >
        <p v-if="!row.tableId" class="filter-links__note">
          {{ $t('filterWidgetSettings.noTable') }}
        </p>
        <p
          v-else-if="row.loaded && !row.fields.length && !row.fieldId"
          class="filter-links__note"
        >
          {{ $t(`filterWidgetSettings.noFields.${widget.filter_type}`) }}
        </p>
        <Dropdown
          v-else
          :model-value="row.fieldId"
          :disabled="!row.loaded"
          :placeholder="$t('filterWidgetSettings.chooseField')"
          @update:model-value="link([row], $event)"
        >
          <DropdownItem
            :name="$t('filterWidgetSettings.notLinked')"
            :value="null"
          />
          <DropdownItem
            v-for="field in row.fields"
            :key="field.id"
            :name="field.name"
            :value="field.id"
            :icon="fieldIcon(field)"
          />
        </Dropdown>
        <template #error>
          {{ $t('filterWidgetSettings.broken') }}
        </template>
      </FormGroup>
      <Button
        v-if="spreadable"
        type="secondary"
        size="small"
        class="margin-bottom-2"
        @click="spread"
      >
        {{ $t('filterWidgetSettings.spread', { field: spreadable.fieldName }) }}
      </Button>
      <p class="filter-links__note">
        {{ $t('filterWidgetSettings.unsupported') }}
      </p>
      <Alert type="info-neutral" class="filter-links__privacy">
        <template #title>{{
          $t('filterWidgetSettings.privacyTitle')
        }}</template>
        <p>{{ $t('filterWidgetSettings.privacy') }}</p>
      </Alert>
    </FormSection>
  </form>
</template>

<script>
import dashboardWidgetSettings from '@jadawel/modules/arabase/dashboard/mixins/dashboardWidgetSettings'
import {
  FILTER_TYPES,
  filterTypeForField,
  linkedWidgetIds,
} from '@jadawel/modules/arabase/dashboard/filters'
import FieldService from '@jadawel/modules/database/services/field'
import { notifyIf } from '@jadawel/modules/core/utils/error'

/**
 * What a filter asks for and which widgets it changes, each through one field of its
 * own table. A link the server no longer applies, because its field is in the trash or
 * became something else, is marked and kept: restoring the field brings it back.
 */
export default {
  name: 'FilterWidgetSettings',
  mixins: [dashboardWidgetSettings],
  data() {
    return { fieldsByTable: {}, saving: 0 }
  },
  computed: {
    types() {
      return FILTER_TYPES
    },
    dateFormats() {
      return ['EU', 'US', 'ISO']
    },
    operators() {
      return (
        FILTER_TYPES.find((type) => type.value === this.widget.filter_type)
          ?.operators || []
      )
    },
    targets() {
      return this.widget.targets || []
    },
    /** The widgets that show data, in the order they are on the board. */
    rows() {
      const get = (name) =>
        this.$store.getters[`${this.storePrefix}dashboardApplication/${name}`]
      return get('getWidgets')
        .filter((widget) => widget.data_source_id)
        .map((widget) => {
          const dataSource = get('getDataSourceById')(widget.data_source_id)
          const tableId = dataSource?.table_id || null
          const all = this.fieldsByTable[tableId]
          const fields = (all || []).filter(
            (field) => filterTypeForField(field) === this.widget.filter_type
          )
          const target = this.targets.find((t) => t.widget_id === widget.id)
          return {
            widget,
            typeName: this.$registry.get('dashboardWidget', widget.type).name,
            tableId,
            tableName: this.tableNames[tableId] || null,
            loaded: all !== undefined,
            fields,
            fieldId: target?.field_id ?? null,
            broken:
              !!target &&
              all !== undefined &&
              (!fields.some((field) => field.id === target.field_id) ||
                (this.saving === 0 &&
                  !linkedWidgetIds(this.widget).includes(widget.id))),
          }
        })
    },
    tableNames() {
      const integrations =
        this.$store.getters[
          `${this.storePrefix}dashboardApplication/getIntegrations`
        ] || []
      return Object.fromEntries(
        integrations
          .flatMap((integration) => integration.context_data?.databases || [])
          .flatMap((database) => database.tables)
          .map((table) => [table.id, table.name])
      )
    },
    tableIds() {
      return [...new Set(this.rows.map((row) => row.tableId).filter(Boolean))]
    },
    /**
     * A linked field that other widgets on the same table could use as well. Linking a
     * whole board to one field is the usual case, and one dropdown each is tedious.
     */
    spreadable() {
      for (const row of this.rows) {
        const field = row.fields.find((f) => f.id === row.fieldId)
        const others = this.rows.filter(
          (other) => other.tableId === row.tableId && other.fieldId === null
        )
        if (field && others.length > 0) {
          return { fieldId: field.id, fieldName: field.name, rows: others }
        }
      }
      return null
    },
  },
  watch: {
    tableIds: {
      handler(ids) {
        ids
          .filter((id) => this.fieldsByTable[id] === undefined)
          .forEach((id) => this.fetchFields(id))
      },
      immediate: true,
    },
  },
  methods: {
    async fetchFields(tableId) {
      try {
        const { data } = await FieldService(this.$client).fetchAll(tableId)
        this.fieldsByTable = { ...this.fieldsByTable, [tableId]: data }
      } catch (error) {
        notifyIf(error, 'dashboard')
      }
    },
    fieldIcon(field) {
      return this.$registry.get('field', field.type).getIconClass()
    },
    changeType(type) {
      if (type !== this.widget.filter_type) {
        // The fields linked so far are of the previous type.
        this.save({
          filter_type: type,
          operator: FILTER_TYPES.find((t) => t.value === type).operators[0],
          targets: [],
        })
      }
    },
    link(rows, fieldId) {
      const ids = rows.map((row) => row.widget.id)
      const targets = this.targets.filter((t) => !ids.includes(t.widget_id))
      if (fieldId !== null) {
        ids.forEach((id) => targets.push({ widget_id: id, field_id: fieldId }))
      }
      this.save({ targets })
    },
    spread() {
      this.link(this.spreadable.rows, this.spreadable.fieldId)
    },
    async save(values) {
      this.saving++
      try {
        await this.updateWidget(values)
      } finally {
        this.saving--
      }
    },
  },
}
</script>
