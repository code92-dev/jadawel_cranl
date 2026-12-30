/**
 * The CSV importer, the paste importer and grid copy/paste all read text through
 * papaparse. These tests keep Arabic text and the usual separators working when
 * that library is upgraded.
 */
import flushPromises from 'flush-promises'

import { TestApp } from '@jadawel/test/helpers/testApp'
import papa from '@jadawel/modules/core/plugins/papa'
import TableCSVImporter from '@jadawel/modules/database/components/table/TableCSVImporter.vue'
import TablePasteImporter from '@jadawel/modules/database/components/table/TablePasteImporter.vue'
import copyPasteHelper from '@jadawel/modules/database/mixins/copyPasteHelper'

const HEADER = ['الاسم', 'المدينة', 'ملاحظة']
const ROWS = [
  // `،` is the Arabic comma. It is text, never a separator.
  ['محمد، علي', 'الرياض', 'قال "مرحبا"'],
  ['سارة', 'جدة', 'سطر أول\nسطر ثان'],
  ['خالد', '', 'أ,ب;ج\tد'],
]

const quote = (value) => `"${value.replaceAll('"', '""')}"`
const toCSV = (rows, separator) =>
  rows.map((row) => row.map(quote).join(separator)).join('\r\n')

describe('CSV parsing', () => {
  let testApp = null
  let $papa = null

  beforeEach(() => {
    testApp = new TestApp()
    $papa = papa({ provide: () => {} }).provide.papa
  })

  afterEach(async () => {
    await testApp.afterEach()
  })

  const importCSV = async (text, columnSeparator = 'auto') => {
    const wrapper = await testApp.mount(TableCSVImporter, {
      props: { importData: null, application: null },
    })
    wrapper.vm.columnSeparator = columnSeparator
    wrapper.vm.rawData = new TextEncoder().encode(text)
    await wrapper.vm.reload()
    await flushPromises()
    expect(wrapper.vm.error).toBe('')
    const [getData] = wrapper.emitted('getData').at(-1)
    const [{ header }] = wrapper.emitted('data').at(-1)
    return { header, data: await getData() }
  }

  test.each([
    ['comma', ','],
    ['semicolon', ';'],
    ['tab', '\t'],
    ['pipe', '|'],
  ])(
    'imports Arabic text separated by a %s, detected or chosen',
    async (_, separator) => {
      const text = toCSV([HEADER, ...ROWS], separator)
      const expected = { header: HEADER, data: ROWS }

      expect(await importCSV(text)).toEqual(expected)
      expect(await importCSV(`\ufeff${text}`)).toEqual(expected)
      expect(await importCSV(text, separator)).toEqual(expected)
    }
  )

  test('detects semicolons when the numbers use a decimal comma', async () => {
    const { header, data } = await importCSV('الصنف;السعر\nقلم;1,5\nدفتر;12,75')
    expect(header).toEqual(['الصنف', 'السعر'])
    expect(data).toEqual([
      ['قلم', '1,5'],
      ['دفتر', '12,75'],
    ])
  })

  test('keeps one column whole when its text holds Arabic commas', async () => {
    const { data } = await importCSV('الاسم\nمحمد، علي\nسارة، نورة')
    expect(data).toEqual([['محمد، علي'], ['سارة، نورة']])
  })

  test('pastes tab separated Arabic text into a new table', async () => {
    const wrapper = await testApp.mount(TablePasteImporter, {
      props: { importData: null, application: null },
    })
    wrapper.vm.values.content = toCSV([HEADER, ...ROWS], '\t')
    await wrapper.vm.reload()
    await flushPromises()

    const [getData] = wrapper.emitted('getData').at(-1)
    expect(await getData()).toEqual(ROWS)
    expect(wrapper.emitted('data').at(-1)[0].header).toEqual(HEADER)
  })

  test('copies grid cells and pastes the same Arabic cells back', async () => {
    const helper = {
      ...copyPasteHelper.methods,
      $papa,
      showCopyClipboardError: () => {},
    }
    const { tsvData } = helper.formatClipboardDataAndStoreRichCopy({
      textData: ROWS,
      jsonData: ROWS,
    })
    const [textData, jsonData] = await helper.extractClipboardData({
      clipboardData: { getData: () => tsvData },
    })
    expect(textData).toEqual(ROWS)
    expect(jsonData).toEqual(ROWS)
  })

  test('a list of names in one cell survives copy and paste', () => {
    const names = ['محمد، علي', 'Smith, John', 'قال "نعم"', 'سارة']
    expect($papa.stringToArray($papa.arrayToString(names))).toEqual(names)
    expect($papa.stringToArray('محمد')).toEqual(['محمد'])
  })
})
