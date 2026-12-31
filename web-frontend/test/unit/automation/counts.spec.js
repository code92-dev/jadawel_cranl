import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { countedBy } from '@jadawel/modules/core/utils/plural'

// The one of the test setup returns the keys.
const { createI18n } = await vi.importActual('vue-i18n')

const read = (module, locale) =>
  JSON.parse(
    readFileSync(
      resolve(process.cwd(), `modules/${module}/locales/${locale}.json`),
      'utf-8'
    )
  )

const i18n = (locale) =>
  createI18n({
    legacy: false,
    locale,
    messages: {
      [locale]: {
        ...read('automation', locale),
        ...read('integrations', locale),
      },
    },
  }).global

describe('the numbers in the texts of automations', () => {
  test.each([
    ['startWorkflowNodeForm.workflowHelper', 1, 'من عملية تشغيل واحدة على'],
    ['startWorkflowNodeForm.workflowHelper', 5, 'من 5 عمليات تشغيل على'],
    ['startWorkflowNodeForm.workflowHelper', 30, 'من 30 عملية تشغيل على'],
    ['gotoNodeForm.destinationHelper', 3, 'الواحد 3 مرات على'],
    ['gotoNodeForm.destinationHelper', 200, 'الواحد 200 مرة على'],
    ['historySidePanel.completedInSeconds', 2, 'خلال ثانيتين.'],
    ['historySidePanel.completedInSeconds', 22, 'خلال 22 ثانية.'],
    ['localJadawelManyRowsServiceForm.limitHelper', 200, '200 صف على'],
    ['localJadawelManyRowsServiceForm.limitHelper', 50, '50 صفًا على'],
    ['coreWaitServiceForm.secondsHelper', 24, '24 ساعة.'],
    ['coreWaitServiceForm.secondsHelper', 0.5, '0.5 ساعة.'],
    ['serviceRefinementForms.filterTabTitle', 11, '11 عامل تصفية'],
    ['serviceRefinementForms.sortTabTitle', 3, '3 ترتيبات'],
    ['aiIntegrationType.overridingProviders', 1, 'إعدادات مزوّد واحد'],
  ])('%s with %d', (key, count, expected) => {
    expect(countedBy(i18n('ar'), key, count)).toContain(expected)
  })

  test('one second is not plural in English', () => {
    const text = (count) =>
      countedBy(i18n('en'), 'historySidePanel.completedInSeconds', count)

    expect(text(1)).toBe('Completed in 1 second.')
    expect(text(22)).toBe('Completed in 22 seconds.')
  })
})
