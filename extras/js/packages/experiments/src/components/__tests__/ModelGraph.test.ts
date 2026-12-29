import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import type { ModelGraphData } from '../../lib/modelGraph'
import ModelWeights from '../ModelWeights.vue'
import { stubVirtualViewport } from '../../../../../tests/virtualViewport'

beforeEach(stubVirtualViewport)
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function blocks(count: number, container = 'layers'): ModelGraphData {
  const graph: ModelGraphData = {
    nodes: [
      { id: 'input', type: 'input' },
      { id: 'embed', type: 'Embedding', module: 'encoder.embed' },
    ],
    edges: [{ from: 'input', to: 'embed', shape: [1, 128] }],
    modules: { encoder: 'Encoder' },
  }
  let previous = 'embed'
  for (let i = 0; i < count; i++) {
    const path = container + '.' + i
    graph.modules![path] = 'Block'
    graph.modules![path + '.attn'] = 'MultiheadAttention'
    graph.nodes.push(
      { id: 'op' + i, type: 'linear', scope: path + '.attn' },
      { id: 'add' + i, type: 'add', scope: path },
    )
    graph.edges.push(
      { from: previous, to: 'op' + i, shape: [1, 128, 256] },
      { from: previous, to: 'add' + i },
      { from: 'op' + i, to: 'add' + i },
    )
    previous = 'add' + i
  }
  graph.nodes.push({ id: 'head', type: 'Linear', module: 'head' }, { id: 'output', type: 'output' })
  graph.edges.push({ from: previous, to: 'head' }, { from: 'head', to: 'output' })
  return graph
}

async function render(graph: ModelGraphData, names: string[]) {
  const layers = names.map((name) => ({
    name,
    shape: [1],
    parameters: 1,
    min: 1,
    max: 1,
    mean: 1,
    std: 0,
    counts: [1],
  }))
  const flow = {
    fitView: vi.fn(),
    setCenter: vi.fn(),
    getViewport: () => ({ x: 0, y: 0, zoom: 1 }),
    setViewport: vi.fn(),
  }
  const wrapper = mount(ModelWeights, {
    props: { summary: { layers }, graph },
    global: {
      directives: { tooltip: {} },
      // jsdom has no layout. Render each slot and record viewport requests.
      stubs: {
        VueFlow: {
          name: 'VueFlow',
          props: ['nodes', 'edges', 'onlyRenderVisibleElements'],
          mounted() {
            this.$emit('pane-ready', flow)
          },
          template: `<div>
          <div v-for="node in nodes" :key="node.id" class="node">
            <slot name="node-model" v-bind="node" />
          </div>
          <span v-for="edge in edges" :key="edge.id" class="edge" @mouseenter="$emit('edge-mouse-enter',{edge})" @mouseleave="$emit('edge-mouse-leave')">{{edge.label}}</span>
        </div>`,
        },
      },
    },
  })
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Graph')!
    .trigger('click')
  return { wrapper, flow }
}

describe('Saved model graph', () => {
  it('folds numbered blocks, merges their edges and centers matches through the stack', async () => {
    const { wrapper, flow } = await render(blocks(12), [
      'layers.7.attn.weight',
      'layers.7.attn.out_proj.bias',
      'head.bias',
    ])
    expect(wrapper.findAll('.name').map((item) => item.text())).toEqual([
      'encoder',
      'layers × 12',
      'head',
    ])
    expect(wrapper.findAll('.edge')).toHaveLength(4)
    expect(wrapper.find('table').exists()).toBe(false)
    await wrapper.findAll('.edge')[1]!.trigger('mouseenter')
    expect(wrapper.text()).toContain('1 × 128 × 256')
    await wrapper.findAll('.edge')[1]!.trigger('mouseleave')
    await wrapper.findAll('.edge')[3]!.trigger('mouseenter')
    expect(wrapper.findAll('.edge').every((edge) => !edge.text())).toBe(true)
    const input = wrapper.get('input')
    await input.setValue('layers.7.attn')
    expect(wrapper.get('.picked .name').text()).toBe('layers.7.attn')
    expect(wrapper.get('tbody').text()).toContain('layers.7.attn.weight')
    expect(wrapper.text()).not.toContain('head.bias')
    expect(wrapper.find('.matches').exists()).toBe(false)
    expect(flow.setCenter).toHaveBeenCalledOnce()
    const canvas = wrapper.getComponent({ name: 'VueFlow' })
    expect(canvas.props('onlyRenderVisibleElements')).toBeDefined()
    expect(canvas.props('edges').some((edge: { type: string }) => edge.type === 'skip')).toBe(true)
    const target = canvas
      .props('nodes')
      .find((node: { data: { name: string } }) => node.data.name === 'layers.7.attn')
    expect(flow.setCenter).toHaveBeenCalledWith(
      target.position.x + target.width / 2,
      target.position.y + target.height / 2,
      { zoom: 1 },
    )
    const oldNodes = wrapper.findAll('.name').map((item) => item.text())
    await input.setValue('missing')
    expect(wrapper.text()).toContain('No layers match')
    expect(wrapper.findAll('.name').map((item) => item.text())).toEqual(oldNodes)
    expect(flow.setCenter).toHaveBeenCalledOnce()
    await input.setValue('ATTN')
    expect(wrapper.text()).toContain('1 of 12')
    await wrapper.get('[aria-label="Next match"]').trigger('click')
    expect(wrapper.text()).toContain('2 of 12')
    expect(wrapper.get('.picked .name').text()).toBe('layers.1.attn')
    await wrapper.get('[aria-label="Previous match"]').trigger('click')
    expect(wrapper.get('.picked .name').text()).toBe('layers.0.attn')
    await input.setValue('out_proj.bias')
    expect(wrapper.get('.picked .name').text()).toBe('layers.7.attn')
    await input.setValue('head.bias')
    expect(wrapper.get('.picked .name').text()).toBe('head')
  })

  it('finds layers by type and marks every match, also inside a folded module', async () => {
    const { wrapper } = await render(blocks(3), ['head.bias'])
    const input = wrapper.get('input')
    const names = (selector: string) => wrapper.findAll(selector + ' .name').map((n) => n.text())

    await input.setValue('linear')
    expect(wrapper.find('.matches').exists()).toBe(false)
    expect(wrapper.get('.picked .type').text()).toBe('Linear')
    expect(names('.matched')).toEqual(['head'])

    await input.setValue('multiheadattention')
    expect(wrapper.text()).toContain('1 of 3')
    // The first match was opened. The other two are still inside the folded stack.
    expect(names('.matched')).toContain('layers.0.attn')
    expect(wrapper.findAll('.holds').length).toBeGreaterThan(0)
    expect(wrapper.get('.holds').attributes('title')).toBe('Matching layers are inside')

    await input.setValue('')
    expect(wrapper.findAll('.matched, .holds')).toHaveLength(0)
  })

  it('filters the layer table by name and by module type and carries the search to the graph', async () => {
    localStorage.removeItem('luml.experiments.weights.folded')
    const names = [
      'encoder.embed.weight',
      'layers.0.attn.weight',
      'layers.1.attn.weight',
      'head.bias',
    ]
    const { wrapper, flow } = await render(blocks(2), names)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Layers')!
      .trigger('click')
    const rows = () => wrapper.findAll('tbody tr').map((row) => row.find('button').text())
    const input = wrapper.get('input')
    expect(rows()).toEqual(names)
    await input.setValue('ATTN')
    expect(rows()).toEqual(['layers.0.attn.weight', 'layers.1.attn.weight'])
    expect(wrapper.get('.found').text()).toBe('2 of 4')
    await input.setValue('linear')
    expect(rows()).toEqual(['head.bias'])
    await input.setValue('missing')
    expect(wrapper.get('.found').text()).toBe('No layers match')
    expect(wrapper.find('table').exists()).toBe(false)

    await input.setValue('linear')
    flow.setCenter.mockClear()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Graph')!
      .trigger('click')
    await new Promise((resolve) => setTimeout(resolve))
    expect((wrapper.get('input').element as HTMLInputElement).value).toBe('linear')
    expect(wrapper.get('.picked .name').text()).toBe('head')
    expect(flow.setCenter).toHaveBeenCalledOnce()
  })

  it('collapses everything back after expanding', async () => {
    localStorage.removeItem('luml.experiments.weights.folded')
    const { wrapper, flow } = await render(blocks(3), ['head.bias'])
    const button = (label: string) => wrapper.findAll('button').find((b) => b.text() === label)
    const names = () => wrapper.findAll('.name').map((item) => item.text())
    const folded = names()
    expect(button('Collapse all')).toBeUndefined()

    await button('Expand all')!.trigger('click')
    await new Promise((resolve) => setTimeout(resolve))
    expect(names().length).toBeGreaterThan(folded.length)
    expect(button('Expand all')).toBeUndefined()

    flow.fitView.mockClear()
    await button('Collapse all')!.trigger('click')
    await new Promise((resolve) => setTimeout(resolve))
    expect(names()).toEqual(folded)
    expect(button('Collapse all')).toBeUndefined()
    expect(button('Expand all')).toBeDefined()
    expect(flow.fitView).toHaveBeenCalledOnce()

    // Opening one module by hand is enough to offer it.
    await wrapper.get('.toggle').trigger('click')
    expect(button('Collapse all')).toBeDefined()
    await wrapper.get('input').setValue('head')
    expect(wrapper.find('.picked').exists()).toBe(true)
    await button('Collapse all')!.trigger('click')
    expect(wrapper.find('.picked').exists()).toBe(false)
  })

  it('opens a layer histogram right under its row', async () => {
    localStorage.removeItem('luml.experiments.weights.folded')
    const { wrapper } = await render(blocks(1), ['encoder.embed.weight', 'head.bias', 'tail'])
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Layers')!
      .trigger('click')
    const rows = () => wrapper.findAll('tbody tr').map((row) => row.find('h4, button').text())
    await wrapper.findAll('tbody tr button')[1]!.trigger('click')
    expect(rows()).toEqual(['encoder.embed.weight', 'head.bias', 'head.bias', 'tail'])
    expect(
      wrapper.findAll('tbody tr')[2]!.find('[aria-label="Distribution of head.bias"]').exists(),
    ).toBe(true)
    await wrapper.findAll('tbody tr button')[0]!.trigger('click')
    expect(rows()).toEqual(['encoder.embed.weight', 'encoder.embed.weight', 'head.bias', 'tail'])
    await wrapper.findAll('tbody tr button')[0]!.trigger('click')
    expect(rows()).toEqual(['encoder.embed.weight', 'head.bias', 'tail'])
  })

  it('tells the range and the number of values of the bar under the pointer', async () => {
    localStorage.removeItem('luml.experiments.weights.folded')
    const wrapper = mount(ModelWeights, {
      props: {
        summary: {
          layers: [
            {
              name: 'w',
              shape: [8],
              parameters: 8,
              min: 0,
              max: 4,
              mean: 2,
              std: 1,
              counts: [1, 5, 0, 2],
            },
          ],
        },
      },
      global: { directives: { tooltip: {} } },
    })
    await nextTick()
    await wrapper.get('tbody tr button').trigger('click')
    const plot = wrapper.get('[aria-label="Distribution of w"]')
    vi.spyOn(plot.element, 'getBoundingClientRect').mockReturnValue({
      left: 100,
      width: 400,
    } as DOMRect)
    expect(wrapper.find('.tip').exists()).toBe(false)
    await plot.trigger('mousemove', { clientX: 250 })
    expect(wrapper.get('.tip').text()).toBe('1 to 2 5 values · 63%')
    expect(wrapper.get('.tip').attributes('style')).toContain('left: 37.5%')
    await plot.trigger('mousemove', { clientX: 101 })
    expect(wrapper.get('.tip').text()).toBe('0 to 1 1 value · 13%')
    await plot.trigger('mouseleave')
    expect(wrapper.find('.tip').exists()).toBe(false)
  })

  it('folds to its title and remembers that', async () => {
    localStorage.removeItem('luml.experiments.weights.folded')
    const { wrapper } = await render(blocks(2), ['head.bias'])
    const fold = wrapper.get('.fold')
    expect(fold.attributes('aria-expanded')).toBe('true')
    await fold.trigger('click')
    expect(fold.attributes('aria-expanded')).toBe('false')
    expect(fold.text()).toContain('1 layer')
    expect(wrapper.find('input').exists()).toBe(false)
    expect(wrapper.find('.node').exists()).toBe(false)
    expect(localStorage.getItem('luml.experiments.weights.folded')).toBe('true')
    await fold.trigger('click')
    expect(wrapper.find('input').exists()).toBe(true)
    localStorage.removeItem('luml.experiments.weights.folded')
  })

  it('selects folded modules, nested stacks and frames by full path, keeping histograms usable', async () => {
    const { wrapper } = await render(blocks(12, 'encoder.layers'), [
      'encoder.weight',
      'encoder.layers.1.bias',
      'encoder.layers.1.attn.weight',
      'encoder.layers.10.weight',
      'head.weight',
    ])
    await wrapper.get('.module .pick').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    await wrapper.get('[aria-label="Open encoder"]').trigger('click')
    expect(wrapper.get('.stack .name').text()).toBe('encoder.layers × 12')
    await wrapper.get('.stack .pick').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    await wrapper.get('[aria-label="Open encoder.layers × 12"]').trigger('click')
    await wrapper.get('[aria-label="Open encoder.layers.1"]').trigger('click')
    await wrapper.get('.frame [title="encoder.layers.1"]').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('tbody').text()).not.toContain('layers.10')
    await wrapper.get('tbody tr').trigger('click')
    expect(wrapper.get('h4').text()).toBe('encoder.layers.1.bias')
    await wrapper.get('[aria-label="Open encoder.layers.1.attn"]').trigger('click')
    expect(wrapper.findAll('.op').map((op) => op.text())).toEqual(
      expect.arrayContaining(['linear', 'add']),
    )
    await wrapper.get('[aria-label="Collapse encoder"]').trigger('click')
    expect(wrapper.find('.op').exists()).toBe(false)
    await wrapper.get('[title="head"]').trigger('click')
    expect(wrapper.find('h4').exists()).toBe(false)
    expect(wrapper.get('tbody').text()).toContain('head.weight')
  })

  it('keeps repeated calls distinct and reports each tensor shape on a shared edge', async () => {
    const { wrapper } = await render(
      {
        nodes: [
          { id: 'x', type: 'input' },
          { id: 'first', type: 'Linear', module: 'block0' },
          { id: 'second', type: 'Linear', module: 'block0' },
          { id: 'last', type: 'Linear', module: 'block1' },
        ],
        edges: [
          { from: 'x', to: 'first' },
          { from: 'first', to: 'second', shape: [2, 4] },
          { from: 'first', to: 'second', shape: [2, 1] },
          { from: 'second', to: 'last' },
        ],
      },
      ['block0.weight', 'block1.bias', 'block10.weight'],
    )
    await wrapper.get('.stack .pick').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    await wrapper.get('[aria-label="Open block × 2"]').trigger('click')
    expect(wrapper.findAll('[title="block0"]')).toHaveLength(2)
    await wrapper.findAll('.edge')[1]!.trigger('mouseenter')
    expect(wrapper.text()).toContain('2 × 4, 2 × 1')
  })

  it('selects unqualified parameters for a root leaf', async () => {
    const { wrapper } = await render(
      { nodes: [{ id: 'Linear', type: 'Linear', module: '' }], edges: [] },
      ['weight', 'bias'],
    )
    await wrapper.get('.pick').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
  })

  it.each([300, 301])('limits Expand all at 300 graph nodes (%s)', async (count) => {
    const graph = blocks(2)
    while (graph.nodes.length < count)
      graph.nodes.push({ id: String(graph.nodes.length), type: 'relu', scope: 'encoder' })
    const { wrapper } = await render(graph, ['head.bias'])
    const button = wrapper.findAll('button').find((button) => button.text() === 'Expand all')!
    expect(button.element.disabled).toBe(count > 300)
    await button.trigger('click')
    expect(wrapper.findAll('.op')).toHaveLength(count > 300 ? 0 : count - 4)
    await wrapper.get('input').setValue('layers.1.attn')
    expect(wrapper.get('.picked .name').text()).toBe('layers.1.attn')
  })
})
