/**
 * `window.jadawel.ui`: the component kit an interactive page can ask for.
 *
 * The kit runs inside the page's sealed frame, where nothing can be imported or
 * fetched, so it has to arrive as text. Each file in `../kit/` is the body of a
 * function that receives one shared `kit` object; this module joins them into
 * one classic script. Preact (MIT) is vendored next to them with its licence.
 *
 * Loaded lazily by the page view, and only for a page that asks for the kit.
 */
import preactSource from '@jadawel/modules/arabase/views/kit/vendor/preact-10.29.8.js.txt?raw'
import hooksSource from '@jadawel/modules/arabase/views/kit/vendor/preact-hooks-10.29.8.js.txt?raw'
import preactLicense from '@jadawel/modules/arabase/views/kit/vendor/preact-LICENSE.txt?raw'
import styles from '@jadawel/modules/arabase/views/kit/kit.css?raw'
import pieceStyles from '@jadawel/modules/arabase/views/kit/pieces.css?raw'
import colors from '@jadawel/modules/arabase/views/kit/colors.css?raw'
import sage from '@jadawel/modules/arabase/views/kit/sage.css?raw'
import texts from '@jadawel/modules/arabase/views/kit/texts.js?raw'
import core from '@jadawel/modules/arabase/views/kit/core.js?raw'
import data from '@jadawel/modules/arabase/views/kit/data.js?raw'
import elements from '@jadawel/modules/arabase/views/kit/elements.js?raw'
import inputs from '@jadawel/modules/arabase/views/kit/inputs.js?raw'
import form from '@jadawel/modules/arabase/views/kit/form.js?raw'
import table from '@jadawel/modules/arabase/views/kit/table.js?raw'
import chart from '@jadawel/modules/arabase/views/kit/chart.js?raw'
import shell from '@jadawel/modules/arabase/views/kit/shell.js?raw'
import live from '@jadawel/modules/arabase/views/kit/live.js?raw'
import pieces from '@jadawel/modules/arabase/views/kit/pieces.js?raw'

// Order matters: each part may use what the parts before it put on `kit`.
const PARTS = [
  ...[texts, core, data, elements, inputs, form, table, chart, shell],
  ...[live, pieces],
]

/** Give a UMD bundle the `module`/`exports` it looks for, and take the result. */
const asModule = (source, name) => `
kit.${name} = (function (require) {
  var exports = {}, module = { exports: exports }
  ;${source}
  return module.exports
})(function () { return kit.preact })`

/**
 * Drop comments and indentation: they are for readers of the source, and make up
 * a third of it. Safe because the kit's files keep comments on their own lines
 * and have no string that runs over several lines; a test runs the result.
 */
const compact = (source) =>
  source
    .replace(/^[ \t]*\/\*[\s\S]*?\*\/[ \t]*$/gm, '')
    .replace(/^[ \t]*\/\/.*$/gm, '')
    .replace(/^\s+/gm, '')

const compactStyles = (source) =>
  source
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/\s*\n\s*/g, ' ')
    .replace(/ ?([{};,]) ?/g, '$1')
    .replace(/: /g, ':')

/** What a look puts after the kit's own colours. The default adds nothing. */
const LOOKS = { mono: '', sage }

const scripts = {}

/**
 * @param {string} look The look the page was made with (`page_app.look`). An
 *   unknown one is drawn in the default.
 * @returns {string} A classic script for an inline `<script>`, to be placed after
 *   the page bootstrap (it reads `window.jadawel`) and before the page's own code.
 */
export function getPageKitScript(look = 'mono') {
  const name = Object.hasOwn(LOOKS, look) ? look : 'mono'
  if (!scripts[name]) {
    scripts[name] = `/* Contains Preact 10.29.8.\n${preactLicense.trim()}\n*/
(function () {
if (!window.jadawel || window.jadawel.ui) return
var kit = { jadawel: window.jadawel, styles: (window.jadawel.kitFonts || '') + ${JSON.stringify(compactStyles(styles + pieceStyles + colors + LOOKS[name]))}, ui: {} }
${asModule(preactSource, 'preact')}
${asModule(hooksSource, 'hooks')}
${PARTS.map((part) => `;(function (kit) {\n${compact(part)}\n})(kit)`).join('\n')}
window.jadawel.ui = kit.ui
})()
`
  }
  return scripts[name]
}

// The face the app itself uses, for Arabic and Latin. The frame can fetch nothing
// and only takes a font as `data:`, so it travels with the page.
const FONT = 'IBM Plex Sans Arabic'
const FONT_WEIGHTS = [400, 500, 600]
const FONT_TIME = 2500
let fonts = null

const asDataUri = (blob) =>
  new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
const readFont = async (weight) => {
  const answer = await fetch(
    `/fonts/ibm-plex-sans-arabic/ibm-plex-sans-arabic-${weight}.woff2`
  )
  if (!answer.ok) throw new Error(`font ${answer.status}`)
  const source = await asDataUri(await answer.blob())
  return `@font-face{font-family:'${FONT}';font-weight:${weight};src:url(${source}) format('woff2')}`
}

/**
 * A script that gives the kit its font, to be placed before the kit's own. Pages
 * with the first look keep the fonts of the reader's device, as they always had.
 * Slow or missing fonts are no reason to hold a page back: then it is empty.
 */
export async function getPageKitFonts(look) {
  if (Object.hasOwn(LOOKS, look) && look !== 'mono') return ''
  fonts = fonts || Promise.all(FONT_WEIGHTS.map(readFont))
  try {
    const faces = await Promise.race([
      fonts,
      new Promise((resolve, reject) =>
        setTimeout(() => reject(new Error('slow')), FONT_TIME)
      ),
    ])
    return `window.jadawel.kitFonts = ${JSON.stringify(faces.join(''))};\n`
  } catch (error) {
    if (error.message !== 'slow') fonts = null
    return ''
  }
}
