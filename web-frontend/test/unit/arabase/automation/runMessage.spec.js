import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mount } from '@vue/test-utils'
import RunMessage from '@jadawel/modules/arabase/automation/components/RunMessage'

// Not imported, that gives compiled messages.
const read = (locale) =>
  JSON.parse(
    readFileSync(
      resolve(process.cwd(), `modules/arabase/locales/${locale}.json`),
      'utf-8'
    )
  )
const en = read('en')
const ar = read('ar')

// The one of the test setup returns the keys.
const { createI18n } = await vi.importActual('vue-i18n')

const details = (code, values = {}) => ({ code, values })

describe('the message of a run', () => {
  const mountMessage = (locale, message, messageDetails) => {
    const { t, te } = createI18n({
      legacy: false,
      locale,
      fallbackLocale: 'en',
      messages: { en, ar, fr: {} },
      missingWarn: false,
      fallbackWarn: false,
    }).global
    return mount(RunMessage, {
      props: { history: { message, message_details: messageDetails } },
      global: { mocks: { $t: t, $te: te, $i18n: { locale } } },
    })
  }

  const show = (...args) => {
    const wrapper = mountMessage(...args)
    expect(wrapper.attributes('dir')).toBe('auto')
    // Without the invisible marks around names.
    return wrapper.text().replace(/[\u2068\u2069]/g, '')
  }

  test.each([
    [1, 'أكثر من مرة.'],
    [2, 'أكثر من مرتين.'],
    [5, 'أكثر من 5 مرات.'],
    [20, 'أكثر من 20 مرة.'],
    [200, 'أكثر من 200 مرة.'],
  ])('it has the plural form of %i', (count, end) => {
    const text = show('ar', 'x', details('too_many_jumps', { count }))
    expect(text).toBe(`أُوقف التشغيل لأنه رجع إلى خطوة سابقة ${end}`)
  })

  test.each([
    ['ar', 0, 'لا يمكن أن تكون في الرقم منازل عشرية.'],
    ['ar', 2, 'يجب ألا يزيد الرقم على منزلتين عشريتين.'],
    ['en', 0, "The number can't have decimal places."],
    ['en', 1, 'The number can have 1 decimal place at most.'],
  ])(
    'a setting with a wrong number, in %s with %i',
    (locale, count, reason) => {
      const value = details('setting_value_error', {
        setting: details('setting_field', { name: 'Age' }),
        error: details('value_too_many_decimals', { count }),
      })
      const start =
        locale === 'ar'
          ? 'قيمة غير صالحة في الحقل «Age»: '
          : 'Wrong value for field “Age”: '
      expect(show(locale, 'x', value)).toBe(start + reason)
    }
  )

  test('it has the messages in a message', () => {
    const value = details('step_failed', {
      workflow: 55,
      error: details('rows_failed', {
        errors: [
          details('row_error', {
            row: 2,
            error: details('field_value_error', {
              field: 'عدد',
              error: details('value_not_a_number'),
            }),
          }),
          details('row_error', {
            row: 4,
            error: details('field_not_found', { field: 'Name' }),
          }),
        ],
      }),
    })

    expect(show('ar', 'x', value)).toBe(
      'فشلت هذه الخطوة. الصف 2: قيمة غير صالحة للحقل «عدد»: ' +
        'يجب أن تكون القيمة رقمًا. الصف 4: لا يوجد في الجدول حقل باسم «Name». ' +
        'لم يُحفظ شيء.'
    )
    expect(show('en', 'x', value)).toBe(
      'This step failed. Row 2: Wrong value for field “عدد”: ' +
        'The value has to be a number. Row 4: The table has no field “Name”. ' +
        'Nothing was saved.'
    )
  })

  test.each([
    ['an old entry', 'ar', null],
    ['an entry of an older server', 'ar', undefined],
    ['an unknown code', 'ar', details('from_the_future')],
    [
      'an unknown code in a message',
      'ar',
      details('step_failed', { error: details('from_the_future') }),
    ],
  ])('it is the stored text for %s', (_, locale, value) => {
    expect(show(locale, 'The stored text.', value)).toBe('The stored text.')
  })

  test('it is in English in a language without translations', () => {
    const value = details('too_many_jumps', { count: 200 })
    expect(show('fr', 'x', value)).toContain('more than 200 times.')
  })

  test('names stay in their own direction', () => {
    const wrapper = mountMessage(
      'ar',
      'x',
      details('field_not_found', { field: 'A (1)' })
    )
    expect(wrapper.text()).toContain('«\u2068A (1)\u2069»')
  })

  test('every message has the same values and plural forms in both languages', () => {
    const forms = (value) =>
      typeof value === 'string' ? [value] : Object.values(value)
    const names = (text) =>
      [...text.matchAll(/\{(\w+)\}/g)].map(([, name]) => name)

    expect(Object.keys(ar.runMessage)).toEqual(Object.keys(en.runMessage))
    Object.entries(ar.runMessage).forEach(([code, value]) => {
      const expected = new Set(forms(en.runMessage[code]).flatMap(names))
      expect([code, new Set(forms(value).flatMap(names))]).toEqual([
        code,
        expected,
      ])
    })
  })
})
