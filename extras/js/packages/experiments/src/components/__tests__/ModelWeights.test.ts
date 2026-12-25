import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import { describe, expect, it } from 'vitest'
import ModelWeights from '../ModelWeights.vue'

const weight = {
  name: 'decoder.proj.weight',
  shape: [80, 256],
  parameters: 20480,
  mean: -0.011,
  std: 0.047,
  min: -2,
  max: 4,
  counts: [10240, 5120, 5120],
}
const bias = {
  name: 'decoder.proj.bias',
  shape: [80],
  parameters: 80,
  mean: 0.25,
  std: 0,
  min: 0.25,
  max: 0.25,
  counts: [80],
}
function render(layers = [weight, bias]) {
  return mount(ModelWeights, {
    props: { summary: { layers } },
    global: { plugins: [PrimeVue] },
  })
}

describe('Saved model weights', () => {
  it('shows named tensors and opens, replaces and closes the selected histogram', async () => {
    const wrapper = render()
    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(
      rows[0]!
        .findAll('td')
        .slice(0, 5)
        .map((cell) => cell.text()),
    ).toEqual(['decoder.proj.weight', '80 × 256', '20.5K', '-0.011', '0.047'])
    expect(wrapper.findAll('tbody .spark path')).toHaveLength(2)
    expect(wrapper.find('h4').exists()).toBe(false)
    await rows[0]!.findAll('td')[1]!.trigger('click')
    expect(wrapper.get('h4').text()).toBe(weight.name)
    expect(wrapper.findAll('.plot span').map((tick) => tick.text())).toEqual(['-2', '1', '4'])
    expect(wrapper.get('svg[role="img"] path').attributes('d')).toBe(
      rows[0]!.get('.spark path').attributes('d'),
    )
    await rows[1]!.get('button').trigger('click')
    expect(wrapper.get('h4').text()).toBe(bias.name)
    expect(wrapper.get('.plot span').text()).toBe('0.25')
    await rows[1]!.trigger('click')
    expect(wrapper.find('h4').exists()).toBe(false)
  })

  it('keeps the Layers view available when no graph is present', async () => {
    const wrapper = render()
    const buttons = wrapper.findAll('button')
    await buttons.find((button) => button.text() === 'Graph')!.trigger('click')
    expect(wrapper.text()).toContain('No graph for this model')
    expect(wrapper.find('table').exists()).toBe(false)
    await buttons.find((button) => button.text() === 'Layers')!.trigger('click')
    expect(wrapper.text()).toContain(weight.name)
  })

  it('opens on the graph, and without the switch when there are no weights', () => {
    const graph = { nodes: [{ id: 'x', type: 'input' }], edges: [] }
    const open = (layers: (typeof weight)[]) =>
      mount(ModelWeights, {
        props: { summary: { layers }, graph, initialView: 'Graph' },
        global: { plugins: [PrimeVue], stubs: { ModelGraph: true } },
      })
    const wrapper = open([weight])
    expect(wrapper.find('model-graph-stub').exists()).toBe(true)
    expect(wrapper.text()).toContain('Layers')
    const bare = open([])
    expect(bare.find('model-graph-stub').exists()).toBe(true)
    expect(bare.text()).not.toContain('Layers')
  })

  it('omits an empty table', () => {
    expect(render([]).text()).toBe('')
  })
})
