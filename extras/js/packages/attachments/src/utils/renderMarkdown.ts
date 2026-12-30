import createDOMPurify from 'dompurify'
import { marked } from 'marked'

// Keep attachment-specific resource rules isolated from the host's other Markdown views.
const purifier = createDOMPurify()
if (purifier.isSupported) {
  purifier.addHook('uponSanitizeAttribute', (node, attr) => {
    if (node.namespaceURI === 'http://www.w3.org/2000/svg') {
      if (['href', 'xlink:href'].includes(attr.attrName))
        attr.keepAttr = /^#[\w.-]+$/.test(attr.attrValue)
      // SVG paint servers may reference a local gradient or marker.
      if (
        ['fill', 'stroke', 'marker-end', 'marker-start', 'marker-mid', 'clip-path'].includes(
          attr.attrName,
        )
      ) {
        attr.keepAttr =
          /^(?:[a-z]+|#[0-9a-f]+|(?:rgb|hsl)a?\([0-9.,% /+-]+\)|url\(#[\w.-]+\))$/i.test(
            attr.attrValue,
          )
      }
    }
    if (attr.attrName === 'src') {
      attr.keepAttr = node.nodeName === 'IMG' && /^data:image\//i.test(attr.attrValue)
    }
  })
}

const FRONT_MATTER = /^\uFEFF?---[ \t]*\r?\n(?:([\s\S]*?)\r?\n)?---[ \t]*(?:\r?\n|$)/
const KEY_LINE = /^[\w.-]+:(?: |$)/
const EMPTY_KEY_LINE = /^[\w.-]+:[ \t]*$/
const LIST_LINE = /^-(?: |$)/

// A column-0 list item belongs to the key above it (`tags:`), possibly after earlier items and their nested lines.
function isYamlMapping(lines: string[]): boolean {
  if (lines.length === 0 || !KEY_LINE.test(lines[0]!)) return false
  let listAllowed = false
  let inList = false
  for (const line of lines) {
    if (LIST_LINE.test(line)) {
      if (!listAllowed) return false
      inList = true
    } else if (KEY_LINE.test(line)) {
      inList = false
      listAllowed = EMPTY_KEY_LINE.test(line)
    } else if (/^[ \t]/.test(line)) {
      listAllowed = inList
    } else if (line.startsWith('#')) {
      listAllowed = inList = false
    } else {
      return false
    }
  }
  return true
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function frontMatterLineHtml(line: string): string {
  const indent = /^[ \t]*/.exec(line)![0]
  const visibleIndent = indent.replace(/\t/g, '    ').replace(/ /g, '&nbsp;')
  return `<p>${visibleIndent}${escapeHtml(line.slice(indent.length))}</p>`
}

// Front matter is shown as written, one plain line per key; parsed as Markdown it becomes a rule and a heading.
// Only a block shaped like a YAML mapping counts, so a document that opens with a `---` rule renders as before.
function renderFrontMatter(source: string): { frontMatterHtml: string; body: string } {
  const match = FRONT_MATTER.exec(source)
  const lines = (match?.[1] ?? '').split(/\r?\n/).filter((line) => line.trim() !== '')
  if (!match || !isYamlMapping(lines)) return { frontMatterHtml: '', body: source }
  return {
    frontMatterHtml: lines.map(frontMatterLineHtml).join(''),
    body: source.slice(match[0].length),
  }
}

export function renderMarkdown(source: string): string {
  const { frontMatterHtml, body } = renderFrontMatter(source)
  const html = frontMatterHtml + marked.parse(body, { async: false })
  return sanitizeMarkup(html)
}

export function sanitizeMarkup(html: string): string {
  return purifier.sanitize(html, {
    // These Markdown elements may have explicit links, but cannot load remote resources.
    ALLOWED_TAGS: [
      'svg',
      'g',
      'path',
      'rect',
      'circle',
      'ellipse',
      'line',
      'polyline',
      'polygon',
      'text',
      'tspan',
      'defs',
      'marker',
      'linearGradient',
      'radialGradient',
      'stop',
      'clipPath',
      'symbol',
      'use',
      'title',
      'desc',
      'a',
      'b',
      'blockquote',
      'br',
      'code',
      'dd',
      'del',
      'details',
      'div',
      'dl',
      'dt',
      'em',
      'h1',
      'h2',
      'h3',
      'h4',
      'h5',
      'h6',
      'hr',
      'i',
      'img',
      'input',
      'kbd',
      'li',
      'ol',
      'p',
      'pre',
      's',
      'span',
      'strong',
      'sub',
      'summary',
      'sup',
      'table',
      'tbody',
      'td',
      'th',
      'thead',
      'tr',
      'ul',
    ],
    ALLOWED_ATTR: [
      'id',
      'viewBox',
      'xmlns',
      'width',
      'height',
      'x',
      'y',
      'x1',
      'x2',
      'y1',
      'y2',
      'd',
      'points',
      'cx',
      'cy',
      'r',
      'rx',
      'ry',
      'transform',
      'fill',
      'stroke',
      'stroke-width',
      'opacity',
      'offset',
      'stop-color',
      'marker-end',
      'marker-start',
      'marker-mid',
      'clip-path',
      'text-anchor',
      'markerWidth',
      'markerHeight',
      'refX',
      'refY',
      'orient',
      'preserveAspectRatio',
      'xlink:href',
      'align',
      'alt',
      'checked',
      'class',
      'colspan',
      'disabled',
      'href',
      'rowspan',
      'src',
      'start',
      'title',
      'type',
    ],
  })
}
