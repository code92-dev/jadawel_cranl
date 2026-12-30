import { readFileSync } from 'node:fs'
import {
  ClientErrorMap,
  ErrorHandler,
} from '@jadawel/modules/core/plugins/clientHandler'

// Importing a locale file gives its compiled messages rather than its texts.
const read = (locale) =>
  JSON.parse(readFileSync(`locales/${locale}.json`, 'utf8'))

describe('ERROR_INTEGRATION_CREDENTIAL_REQUIRED', () => {
  it.each([
    ['en', /was not saved.*enter that secret again/],
    ['ar', /لم يُحفظ التكامل.*أدخله مرة أخرى/],
  ])('says in %s that the secret must be entered again', (language, text) => {
    const locale = read(language)
    const t = (key) =>
      key.split('.').reduce((value, part) => value?.[part], locale)
    const app = { $i18n: { t } }
    const handler = new ErrorHandler(
      {},
      app,
      new ClientErrorMap(app),
      { status: 400 },
      'ERROR_INTEGRATION_CREDENTIAL_REQUIRED',
      '`password` must be supplied again when `host` changes.'
    )
    const { title, message } = handler.getMessage()
    expect(title).toBe(locale.clientHandler.integrationCredentialRequiredTitle)
    expect(message).toMatch(text)
  })
})
