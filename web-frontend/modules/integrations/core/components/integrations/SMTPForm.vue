<template>
  <div>
    <FormGroup
      :label="$t('smtpForm.host')"
      required
      small-label
      class="margin-bottom-2"
      :error-message="getFirstErrorMessage('host')"
    >
      <FormInput
        v-model="v$.values.host.$model"
        :placeholder="$t('smtpForm.hostPlaceholder')"
        @blur="v$.values.host.$touch()"
      />
    </FormGroup>

    <FormGroup
      :label="$t('smtpForm.port')"
      required
      small-label
      class="margin-bottom-2"
      :error-message="getFirstErrorMessage('port')"
    >
      <FormInput
        v-model="v$.values.port.$model"
        type="number"
        :placeholder="$t('smtpForm.portPlaceholder')"
        :to-value="(value) => parseInt(value)"
        @blur="v$.values.port.$touch()"
      />
    </FormGroup>

    <FormGroup
      :label="$t('smtpForm.useTls')"
      small-label
      class="margin-bottom-2"
    >
      <Checkbox v-model="values.use_tls" />
    </FormGroup>

    <FormGroup
      :label="$t('smtpForm.username')"
      small-label
      class="margin-bottom-2"
    >
      <FormInput
        v-model="values.username"
        :placeholder="$t('smtpForm.usernamePlaceholder')"
      />
    </FormGroup>

    <FormGroup
      :label="$t('smtpForm.password')"
      small-label
      :required="needsPasswordAgain"
      :error-message="getFirstErrorMessage('password')"
    >
      <FormInput
        v-model="v$.values.password.$model"
        type="password"
        autocomplete="new-password"
        :placeholder="
          hasPassword
            ? $t('smtpForm.passwordKeepPlaceholder')
            : $t('smtpForm.passwordPlaceholder')
        "
      />
    </FormGroup>
  </div>
</template>

<script>
import form from '@jadawel/modules/core/mixins/form'
import {
  helpers,
  required,
  integer,
  minValue,
  maxValue,
} from '@vuelidate/validators'
import { useVuelidate } from '@vuelidate/core'

export default {
  name: 'SMTPForm',
  mixins: [form],
  props: {
    application: {
      type: Object,
      required: true,
    },
  },
  setup() {
    return { v$: useVuelidate() }
  },
  data() {
    return {
      values: {
        host: '',
        port: 587,
        use_tls: true,
        username: '',
        password: '',
      },
      allowedValues: ['host', 'port', 'use_tls', 'username', 'password'],
    }
  },
  computed: {
    // The API never returns the password itself, only whether one is saved.
    hasPassword() {
      return this.defaultValues.has_password === true
    },
    /**
     * Mirrors the backend: the saved password isn't sent to another server. Without
     * a username it isn't used, and it's cleared instead.
     */
    needsPasswordAgain() {
      return (
        this.hasPassword &&
        !!this.values.username &&
        ['host', 'port', 'use_tls'].some(
          (name) => this.values[name] !== this.defaultValues[name]
        )
      )
    },
  },
  methods: {
    getFormValues(deep = false) {
      const { password, ...values } = form.methods.getFormValues.call(
        this,
        deep
      )
      // `has_password` is read-only in the API, but the store keeps the submitted
      // values, and it's needed when the form is opened again.
      if (password) {
        return { ...values, password, has_password: true }
      }
      if (this.hasPassword && !values.username) {
        return { ...values, password: null, has_password: false }
      }
      // Omitted, the saved password is kept.
      return values
    },
  },
  validations() {
    return {
      values: {
        host: { required },
        port: {
          required,
          integer,
          minValue: minValue(1),
          maxValue: maxValue(65535),
        },
        use_tls: {},
        username: {},
        password: {
          requiredAgain: helpers.withMessage(
            this.$t('smtpForm.passwordRequiredAgain'),
            (value) => !this.needsPasswordAgain || !!value
          ),
        },
      },
    }
  },
}
</script>
