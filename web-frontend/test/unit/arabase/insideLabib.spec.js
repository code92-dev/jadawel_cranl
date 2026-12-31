import {
  isInLabib,
  isLabibBrowser,
} from '@jadawel/modules/arabase/labib/inside'

const CHROME =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36'

describe("Labib's own window", () => {
  test('is known by the name it adds, and nothing else is', () => {
    expect(isLabibBrowser(`${CHROME} LabibApp/2026.1231.1`)).toBe(true)
    for (const other of [CHROME, '', undefined, `${CHROME} NotLabibApp/1`]) {
      expect(isLabibBrowser(other)).toBe(false)
    }
    expect(isInLabib()).toBe(false)
  })
})
