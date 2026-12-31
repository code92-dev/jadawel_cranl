import { counted, pluralKeys } from '@jadawel/modules/core/utils/plural'

// Keeps a name or a text in another language in its own direction, whatever is around it.
const isolate = (text) => `\u2068${text}\u2069`

function valueText(vm, value) {
  if (Array.isArray(value)) {
    const texts = value.map((item) => valueText(vm, item))
    return texts.includes(null) ? null : texts.join(' ')
  }
  if (value && typeof value === 'object') {
    return translate(vm, value)
  }
  return typeof value === 'string' ? isolate(value) : value
}

function translate(vm, { code, values }) {
  const texts = {}
  for (const [name, value] of Object.entries(values || {})) {
    texts[name] = valueText(vm, value)
    if (texts[name] === null) {
      return null
    }
  }

  const key = `runMessage.${code}`
  if (vm.$te(key)) {
    return vm.$t(key, texts)
  }
  const { count } = texts
  return typeof count === 'number' &&
    pluralKeys(key, vm.$i18n.locale, count).some((plural) => vm.$te(plural))
    ? counted(vm, key, count, texts)
    : null
}

/**
 * The message of a run or of one of its steps in the language of the reader. The stored
 * English text is used for an entry without a code, and when any part of the message has
 * no translation. `vm` is anything with `$t`, `$te` and `$i18n`.
 */
export function runMessage(vm, { message, message_details: details }) {
  return (details?.code && translate(vm, details)) || message
}
