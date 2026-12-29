import { describe, expect, it } from 'vitest'
import { renderMarkdown } from '../renderMarkdown'

function paragraphs(html: string): string[] {
  const container = document.createElement('div')
  container.innerHTML = html
  return [...container.querySelectorAll('p')].map((p) => p.textContent ?? '')
}

const SKILL = [
  '---',
  'name: feature-review',
  'description: Review a feature before it is merged.',
  '---',
  '',
  '# Feature review',
  '',
  'Body text.',
].join('\n')

describe('renderMarkdown front matter', () => {
  it('renders front matter as plain lines without a heading or rule', () => {
    const html = renderMarkdown(SKILL)
    expect(html).not.toContain('<h2')
    expect(html).not.toContain('<hr')
    expect(paragraphs(html).slice(0, 2)).toEqual([
      'name: feature-review',
      'description: Review a feature before it is merged.',
    ])
  })

  it('still renders the body as Markdown', () => {
    const html = renderMarkdown(SKILL)
    expect(html).toContain('<h1>Feature review</h1>')
    expect(html).toContain('<p>Body text.</p>')
  })

  it('keeps every key in file order, with colons and quotes as written', () => {
    const source = '---\nname: a\nversion: "1.0"\nurl: http://x.io:80/y\nlicense: MIT\n---\nText'
    expect(paragraphs(renderMarkdown(source))).toEqual([
      'name: a',
      'version: "1.0"',
      'url: http://x.io:80/y',
      'license: MIT',
      'Text',
    ])
  })

  it('handles CRLF line endings', () => {
    const html = renderMarkdown('---\r\nname: a\r\ndescription: b\r\n---\r\n\r\n# Title\r\n')
    expect(html).not.toContain('<h2')
    expect(paragraphs(html)).toEqual(['name: a', 'description: b'])
    expect(html).toContain('<h1>Title</h1>')
  })

  it('renders an empty block as before', () => {
    expect(renderMarkdown('---\n---\n# Title\n')).toBe('<hr>\n<hr>\n<h1>Title</h1>\n')
  })

  it('renders a block with only blank lines as before', () => {
    expect(renderMarkdown('---\n\n---\nText')).toBe('<hr>\n<hr>\n<p>Text</p>\n')
  })

  it('renders a document that opens with a rule as before', () => {
    const source =
      '---\n\nThis is **bold** intro with a [link](https://x.io).\n\n- item 1\n- item 2\n\n---\n\n## Section\n\nMore.\n'
    expect(renderMarkdown(source)).toBe(
      '<hr>\n<p>This is <strong>bold</strong> intro with a <a href="https://x.io">link</a>.</p>\n' +
        '<ul>\n<li>item 1</li>\n<li>item 2</li>\n</ul>\n<hr>\n<h2>Section</h2>\n<p>More.</p>\n',
    )
  })

  it('renders a block with a prose line as before', () => {
    expect(renderMarkdown('---\nname: a\nJust some prose here.\n---\nText')).toBe(
      '<hr>\n<h2>name: a\nJust some prose here.</h2>\n<p>Text</p>\n',
    )
  })

  it('renders a block with a top-level list as before', () => {
    expect(renderMarkdown('---\n- item 1\n- item 2\n---\nText')).toBe(
      '<hr>\n<ul>\n<li>item 1</li>\n<li>item 2</li>\n</ul>\n<hr>\n<p>Text</p>\n',
    )
  })

  it('keeps the indent of nested values and shows comment lines', () => {
    const source =
      '---\nname: a\n# skill metadata\nmetadata:\n  owner: team\n  tags:\n    - x\n---\n'
    expect(paragraphs(renderMarkdown(source))).toEqual([
      'name: a',
      '# skill metadata',
      'metadata:',
      '\u00a0\u00a0owner: team',
      '\u00a0\u00a0tags:',
      '\u00a0\u00a0\u00a0\u00a0- x',
    ])
  })

  it('accepts a column-0 list under a key without a value', () => {
    expect(renderMarkdown('---\nname: a\ntags:\n- a\n- b\n---\n\n# T\n')).toBe(
      '<p>name: a</p><p>tags:</p><p>- a</p><p>- b</p><h1>T</h1>\n',
    )
  })

  it('accepts nested lines under a column-0 list item', () => {
    const source = '---\nname: a\ntools:\n- name: x\n  mode: y\n- z\n---\n'
    expect(paragraphs(renderMarkdown(source))).toEqual([
      'name: a',
      'tools:',
      '- name: x',
      '\u00a0\u00a0mode: y',
      '- z',
    ])
  })

  it('renders a list with no key before it as before', () => {
    expect(renderMarkdown('---\n- a\n- b\n---\n')).toBe(
      '<hr>\n<ul>\n<li>a</li>\n<li>b</li>\n</ul>\n<hr>\n',
    )
  })

  it('renders a list after a key with a value as before', () => {
    expect(renderMarkdown('---\nname: a\n- b\n---\n')).toBe(
      '<hr>\n<p>name: a</p>\n<ul>\n<li>b</li>\n</ul>\n<hr>\n',
    )
  })

  it('accepts a byte order mark before the block', () => {
    const html = renderMarkdown('\uFEFF---\nname: a\n---\n# Title\n')
    expect(html).not.toContain('<hr')
    expect(paragraphs(html)).toEqual(['name: a'])
    expect(html).toContain('<h1>Title</h1>')
  })

  it('escapes markup in front matter values', () => {
    const html = renderMarkdown('---\ndescription: <script>alert(1)</script> & <b>x</b>\n---\n')
    expect(html).not.toContain('<script')
    expect(html).not.toContain('<b>')
    expect(paragraphs(html)).toEqual(['description: <script>alert(1)</script> & <b>x</b>'])
  })

  it('renders as before when the closing line is missing', () => {
    const source = '---\nname: a\n\n# Title\n'
    expect(renderMarkdown(source)).toContain('<hr>')
    expect(renderMarkdown(source)).toContain('<h1>Title</h1>')
  })

  it('ignores a block that does not start on the first line', () => {
    const html = renderMarkdown('Intro\n\n---\nname: a\n---\n')
    expect(html).toContain('<hr>')
    expect(html).toContain('<h2>name: a</h2>')
  })

  it('leaves a file without front matter unchanged', () => {
    expect(renderMarkdown('# Title\n\nText\n')).toBe('<h1>Title</h1>\n<p>Text</p>\n')
  })

  it('keeps a horizontal rule later in the body', () => {
    const html = renderMarkdown(`${SKILL}\n\n---\n\nAfter the rule.`)
    expect(html).toContain('<hr>')
    expect(html).toContain('<p>After the rule.</p>')
  })
})
