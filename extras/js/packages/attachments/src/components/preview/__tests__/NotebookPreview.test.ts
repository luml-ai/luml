import { Blob as NodeBlob } from 'node:buffer'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import FilePreview from '../../FilePreview.vue'

enableAutoUnmount(afterEach)
beforeEach(() => vi.stubGlobal('Blob', NodeBlob))
afterEach(() => vi.unstubAllGlobals())

async function openNotebook(content: string) {
  const wrapper = mount(FilePreview, {
    props: { fileName: 'report.IPYNB', source: new Blob([content]) },
  })
  await flushPromises()
  return wrapper
}

const code = (outputs: unknown[]) => ({
  cell_type: 'code',
  execution_count: 7,
  source: ['def run():\n', '    return 42'],
  outputs,
})
const display = (data: Record<string, unknown>) => ({ output_type: 'display_data', data })
const notebook = (...cells: unknown[]) => JSON.stringify({ nbformat: 4, cells })

describe('notebook preview', () => {
  it('shows formatted markdown, read-only highlighted code, outputs and raw text in order', async () => {
    const wrapper = await openNotebook(
      notebook(
        { cell_type: 'markdown', source: ['# ', 'Results'] },
        code([
          { output_type: 'stream', name: 'stdout', text: ['a\n', 'b'] },
          { output_type: 'execute_result', data: { 'text/plain': '42' } },
          { output_type: 'error', traceback: ['\x1b[31mTraceback\x1b[0m', 'ValueError'] },
        ]),
        { cell_type: 'raw', source: '<b>notes</b>' },
      ),
    )
    expect(wrapper.get('h1').text()).toBe('Results')
    expect(wrapper.text()).toContain('[7]')
    expect(wrapper.get('.cm-content').attributes('contenteditable')).toBe('false')
    expect(wrapper.findAll('.cm-line span').map((span) => span.text())).toContain('def')
    expect(wrapper.findAll('h1, .cm-line, pre').map((node) => node.text())).toEqual([
      'Results',
      'def run():',
      'return 42',
      'a\nb',
      '42',
      'Traceback\nValueError',
      '<b>notes</b>',
    ])
  })

  it('prefers rich results to plain fallbacks and shows a placeholder for widgets', async () => {
    const wrapper = await openNotebook(
      notebook(
        code([
          display({
            'text/plain': 'fallback',
            'text/html': ['<table><tr>', '<td>Result</td></tr></table>'],
          }),
          display({ 'text/markdown': '**done**' }),
          display({ 'image/png': ['YW', 'Jj'] }),
          display({ 'image/jpeg': 'ZGVm' }),
          display({ 'application/json': { answer: 42 } }),
          display({ 'application/vnd.jupyter.widget-view+json': {}, 'text/plain': 'fallback' }),
        ]),
      ),
    )
    expect(wrapper.get('table td').text()).toBe('Result')
    expect(wrapper.get('strong').text()).toBe('done')
    expect(wrapper.findAll('img').map((img) => img.attributes('src'))).toEqual([
      'data:image/png;base64,YWJj',
      'data:image/jpeg;base64,ZGVm',
    ])
    expect(JSON.parse(wrapper.get('pre').text())).toEqual({ answer: 42 })
    expect(wrapper.text()).toMatch(/widget/i)
    expect(wrapper.text()).not.toContain('fallback')
  })

  it('sanitises markdown, HTML and SVG and keeps the local drawing', async () => {
    const html = '<script>bad()</script><img src="https://example.com/image" onerror="bad()">'
    const svg =
      '<svg xmlns="http://www.w3.org/2000/svg" onload="bad()"><script>bad()</script><rect width="8" height="8"/></svg>'
    const wrapper = await openNotebook(
      notebook(
        { cell_type: 'markdown', source: html },
        code([
          display({ 'text/html': html }),
          display({ 'text/markdown': html }),
          display({ 'image/svg+xml': svg }),
        ]),
      ),
    )
    expect(wrapper.find('script, [onerror], [onload], img[src^="https:"]').exists()).toBe(false)
    const source = wrapper.get('img[src^="data:image/svg+xml"]').attributes('src')!
    const drawing = decodeURIComponent(source.slice(source.indexOf(',') + 1))
    expect(drawing).toContain('<rect')
    expect(drawing).not.toMatch(/script|onload|bad\(/)
  })

  it.each([
    ['{', 'Invalid notebook JSON'],
    ['{"nbformat":3}', 'Unsupported notebook format'],
    ['null', 'Invalid notebook'],
    ['{"nbformat":4}', 'Invalid notebook'],
    [notebook({ cell_type: 'raw', source: [123] }), 'Invalid notebook'],
    [notebook(code([null])), 'Invalid notebook'],
    [notebook(), 'No cells'],
  ])('shows a clear state for %s', async (content, message) => {
    const wrapper = await openNotebook(content!)
    expect(wrapper.text()).toContain(message)
  })
})
