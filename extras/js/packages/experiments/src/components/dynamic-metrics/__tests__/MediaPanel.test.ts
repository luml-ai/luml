import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, ref, shallowRef } from 'vue'
import PrimeVue from 'primevue/config'
import ToastService from 'primevue/toastservice'
import Tooltip from 'primevue/tooltip'
import { captureFrame } from '@/helpers/videoFrame'
import { useMediaSteps } from '@/hooks/useMediaSteps'
import { PanelProviderKey } from '@/hooks/usePanelProvider'
import type { ExperimentSnapshotProvider } from '@/interfaces/interfaces'
import type { MediaKind } from '@/metric-buckets/types'
import type { MediaSettings } from '@/panels/storage'
import MediaPanel from '../MediaPanel.vue'
import { installIntersectionObserver, settle } from './helpers/plotlyMock'

vi.mock('@/helpers/videoFrame', () => ({ captureFrame: vi.fn() }))

const capture = vi.mocked(captureFrame)
let viewport: ReturnType<typeof installIntersectionObserver>
let wrapper: VueWrapper | null = null

beforeEach(() => {
  viewport = installIntersectionObserver()
  let urls = 0
  vi.spyOn(URL, 'createObjectURL').mockImplementation(() => `blob:${++urls}`)
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})
  capture.mockReset().mockResolvedValue('data:frame')
})

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function mountPanel(kind: MediaKind, steps: number[], view: MediaSettings['view'] = 'step') {
  const extension = kind === 'audio' ? 'wav' : 'mp4'
  const logged = { steps, fails: false }
  const readAttachment = vi.fn(async (_id: string, _path: string) => new Blob(['media']))
  const provider = {
    getMediaItems: async () =>
      logged.fails
        ? [{ modelId: 'm', ok: false, error: { message: 'Busy' } }]
        : [
            {
              modelId: 'm',
              ok: true,
              value: ['generated', 'reference'].flatMap((item) =>
                logged.steps.map((step) => ({
                  item,
                  step,
                  file_path: `_media/panels/${item}-${step}.${extension}`,
                })),
              ),
            },
          ],
    readAttachment,
  }
  const runs = shallowRef(new Map([['m', kind]]))
  const Host = defineComponent({
    components: { MediaPanel },
    setup() {
      const settings = ref<MediaSettings>({ view, picked: [] })
      return { ...useMediaSteps(), runs, settings, models: { m: { name: 'M', color: 'red' } } }
    },
    template: `<MediaPanel v-model:step="step" name="media" :runs="runs" :models-info="models"
      :settings="settings" :steps="linkedSteps" @steps="updateSteps('media', $event)" />`,
  })
  wrapper = mount(Host, {
    attachTo: document.body,
    global: {
      plugins: [createPinia(), [PrimeVue, { unstyled: true }], ToastService],
      provide: { [PanelProviderKey]: provider as unknown as ExperimentSnapshotProvider },
      directives: { tooltip: Tooltip },
      stubs: {
        DynamicMetricsItemContent: { template: '<div><slot name="actions" /><slot /></div>' },
        Dialog: {
          props: ['visible', 'header'],
          template: '<div v-if="visible" class="dialog">{{ header }}<slot /></div>',
        },
      },
    },
  })
  await settle()
  return {
    view: wrapper,
    logged,
    readAttachment,
    async refresh() {
      runs.value = new Map(runs.value)
      await settle()
    },
  }
}

const shownStep = (view: VueWrapper) => Number(view.get('.slider > span').text())

describe('step slider', () => {
  function track(view: VueWrapper) {
    const element = view.get('[data-pc-name="slider"]').element as HTMLElement
    vi.spyOn(element, 'offsetWidth', 'get').mockReturnValue(200)
    vi.spyOn(element, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0 } as DOMRect)
  }
  async function move(x: number) {
    document.dispatchEvent(new MouseEvent('mousemove', { clientX: x }))
    await settle(1)
  }

  it('switches between two steps while dragging, without reaching the very end', async () => {
    const { view } = await mountPanel('audio', [1100, 1200])
    track(view)
    expect(shownStep(view)).toBe(1200)
    await view.get('[role="slider"]').trigger('mousedown')
    await move(120)
    expect(shownStep(view)).toBe(1200)
    await move(20)
    expect(shownStep(view)).toBe(1100)
    await move(190)
    expect(shownStep(view)).toBe(1200)
    document.dispatchEvent(new MouseEvent('mouseup'))
    await move(0)
    expect(shownStep(view)).toBe(1200)
  })

  it('walks through every one of many steps by drag and by keyboard', async () => {
    const steps = Array.from({ length: 11 }, (_, i) => i * 50)
    const { view } = await mountPanel('audio', steps)
    track(view)
    const thumb = view.get('[role="slider"]')
    await thumb.trigger('mousedown')
    for (const [index, step] of steps.entries()) {
      await move(index * 20 + (index ? -4 : 4))
      expect(shownStep(view)).toBe(step)
    }
    document.dispatchEvent(new MouseEvent('mouseup'))
    for (const step of steps.slice(0, -1).reverse()) {
      await thumb.trigger('keydown', { code: 'ArrowLeft' })
      expect(shownStep(view)).toBe(step)
    }
  })
})

describe('linked step sliders', () => {
  async function mountPair() {
    const logged: Record<string, number[]> = { a: [0, 10, 20], b: [0, 10, 20, 30] }
    const provider = {
      getMediaItems: async (name: string) => [
        {
          modelId: 'm',
          ok: true,
          value: logged[name]!.map((step) => ({
            item: 'x',
            step,
            file_path: `_media/panels/${name}-${step}.png`,
          })),
        },
      ],
      readAttachment: async () => new Blob(['media']),
    }
    const Host = defineComponent({
      components: { MediaPanel },
      setup() {
        const settings = ref<Record<string, MediaSettings>>({})
        const runs = new Map<string, MediaKind>([['m', 'image']])
        return { ...useMediaSteps(), runs, settings, models: { m: { name: 'M', color: 'red' } } }
      },
      template: `<MediaPanel v-for="name in ['a', 'b']" :key="name" :class="name" :name="name"
        v-model:step="step" :runs="runs" :models-info="models" :settings="settings[name]"
        :steps="linkedSteps" :linkable="linkable"
        @steps="(steps, linked) => updateSteps(name, steps, linked)"
        @settings="settings[name] = $event" />`,
    })
    wrapper = mount(Host, {
      attachTo: document.body,
      global: {
        plugins: [createPinia(), [PrimeVue, { unstyled: true }], ToastService],
        provide: { [PanelProviderKey]: provider as unknown as ExperimentSnapshotProvider },
        directives: { tooltip: Tooltip },
        stubs: {
          DynamicMetricsItemContent: {
            template: '<div><slot name="actions" /><slot /></div>',
          },
        },
      },
    })
    await settle()
    const view = wrapper
    const panel = (name: string) => view.get(`.${name}`)
    return {
      view,
      panel,
      shown: (name: string) => Number(panel(name).get('.slider > span').text()),
      max: (name: string) => Number(panel(name).get('[role="slider"]').attributes('aria-valuemax')),
      left: (name: string) =>
        panel(name).get('[role="slider"]').trigger('keydown', { code: 'ArrowLeft' }),
    }
  }

  it('moves both sliders together and says so', async () => {
    const { panel, shown, left } = await mountPair()
    expect([shown('a'), shown('b')]).toEqual([30, 30])
    await left('a')
    expect([shown('a'), shown('b')]).toEqual([20, 20])
    const toggle = panel('a').get('.link')
    expect(toggle.attributes('aria-pressed')).toBe('true')
    expect(toggle.attributes('aria-label')).toBe(
      'a: Step sliders of media panels move together. Click to move this one on its own.',
    )
  })

  it('moves an unlinked slider alone, over its own steps, and links it back', async () => {
    const { panel, shown, max, left } = await mountPair()
    await left('a')
    await panel('a').get('.link').trigger('click')
    await settle(1)
    expect(panel('a').get('.link').attributes('aria-pressed')).toBe('false')
    expect(panel('a').get('.link').attributes('aria-label')).toBe(
      'a: This step slider moves on its own. Click to move it with the other media panels.',
    )
    expect([shown('a'), max('a')]).toEqual([20, 2])

    await left('a')
    expect([shown('a'), shown('b')]).toEqual([10, 20])
    await left('b')
    expect([shown('a'), shown('b')]).toEqual([10, 10])
    await left('b')
    expect([shown('a'), shown('b')]).toEqual([10, 0])

    await panel('a').get('.link').trigger('click')
    await settle(1)
    expect([shown('a'), shown('b')]).toEqual([0, 0])
  })

  it('keeps a picture on screen until the next step is read', async () => {
    const { panel, left } = await mountPair()
    const picture = () => panel('b').find('img')
    const first = picture().attributes('src')
    expect(first).toBeTruthy()
    await left('b')
    expect(picture().exists()).toBe(true)
    expect(picture().attributes('src')).toBe(first)
    // Until then it is marked as not the selected step's picture.
    expect(panel('b').find('.content-image.stale').exists()).toBe(true)
    expect(picture().attributes('alt')).toContain('(loading)')
    expect(panel('b').get('.open').attributes('aria-busy')).toBe('true')
    await settle()
    expect(picture().attributes('src')).not.toBe(first)
    expect(panel('b').find('.content-image.stale').exists()).toBe(false)
    expect(panel('b').get('.open').attributes('aria-busy')).toBeUndefined()
  })

  it('jumps to the next and the previous logged step with the arrows', async () => {
    const { panel, shown } = await mountPair()
    const [previous, next] = panel('b').findAll('.jump')
    expect(next!.attributes('disabled')).toBeDefined()
    await previous!.trigger('click')
    await previous!.trigger('click')
    expect([shown('a'), shown('b')]).toEqual([10, 10])
    await next!.trigger('click')
    expect([shown('a'), shown('b')]).toEqual([20, 20])
    for (let i = 0; i < 2; i++) await previous!.trigger('click')
    expect(shown('b')).toBe(0)
    expect(previous!.attributes('disabled')).toBeDefined()
  })

  it('says that the slider stops only at steps with logged media', async () => {
    const { panel } = await mountPair()
    expect(panel('a').get('.label').attributes('aria-label')).toBe(
      'The slider stops only at steps where media was logged in the linked media panels: ' +
        '4 steps, from 0 to 30.',
    )
    await panel('a').get('.link').trigger('click')
    await settle(1)
    expect(panel('a').get('.label').attributes('aria-label')).toBe(
      'The slider stops only at steps where media was logged in this panel: ' +
        '3 steps, from 0 to 20.',
    )
  })

  it('offers no link toggle to the only media panel', async () => {
    const { view } = await mountPanel('audio', [1, 2])
    expect(view.find('.link').exists()).toBe(false)
  })
})

describe('audio playback', () => {
  const players = (view: VueWrapper) => view.findAll('audio').map((audio) => audio.element)

  it('keeps players through a refresh, a failed refresh, and a step logged while playing', async () => {
    const { view, logged, readAttachment, refresh } = await mountPanel('audio', [1100, 1200])
    const before = players(view)
    const sources = before.map((audio) => audio.src)
    expect(before).toHaveLength(2)
    before[0]!.dispatchEvent(new Event('play'))
    await refresh()
    logged.steps = [1100, 1200, 1300]
    await refresh()
    logged.fails = true
    await refresh()
    expect(players(view)).toEqual(before)
    players(view).forEach((audio, index) => expect(audio).toBe(before[index]))
    expect(players(view).map((audio) => audio.src)).toEqual(sources)
    expect(readAttachment).toHaveBeenCalledTimes(2)
    expect(URL.revokeObjectURL).not.toHaveBeenCalled()
  })

  it('follows the latest step when nothing was played', async () => {
    const { view, logged, refresh } = await mountPanel('audio', [1100, 1200])
    logged.steps = [1100, 1200, 1300]
    await refresh()
    expect(shownStep(view)).toBe(1300)
  })

  it('replaces the players when the step changes', async () => {
    const { view, readAttachment } = await mountPanel('audio', [1100, 1200])
    const [old] = players(view)
    const source = old!.src
    view.getComponent({ name: 'Slider' }).vm.$emit('update:modelValue', 0)
    await settle()
    expect(old!.isConnected).toBe(false)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(source)
    expect(players(view)).toHaveLength(2)
    expect(readAttachment).toHaveBeenLastCalledWith('m', '_media/panels/reference-1100.wav')
  })
})

describe('video grid', () => {
  it('captures a frame only for cells in view and keeps it after they leave', async () => {
    const { view, readAttachment } = await mountPanel('video', [1, 2, 3], 'grid')
    const cells = view.findAll('.media-tile')
    expect(cells).toHaveLength(6)
    expect(readAttachment).not.toHaveBeenCalled()
    expect(cells[0]!.find('[data-pc-name="skeleton"]').exists()).toBe(true)

    viewport.setVisible(cells[0]!.element, true)
    await settle()
    expect(readAttachment.mock.calls).toEqual([['m', '_media/panels/generated-1.mp4']])
    expect(cells[0]!.get('img').attributes('src')).toBe('data:frame')
    expect(cells[0]!.find('.badge').exists()).toBe(true)
    expect(cells[1]!.find('img').exists()).toBe(false)
    expect(view.find('video').exists()).toBe(false)

    viewport.setVisible(cells[0]!.element, false)
    await settle()
    viewport.setVisible(cells[0]!.element, true)
    await settle()
    expect(cells[0]!.find('img').exists()).toBe(true)
    expect(capture).toHaveBeenCalledTimes(1)
  })

  it('opens the recording on click', async () => {
    const { view } = await mountPanel('video', [1, 2], 'grid')
    await view.get('[aria-label="Play step 2"]').trigger('click')
    await settle()
    expect(view.get('.dialog').text()).toContain('media · generated · step 2')
    expect(view.get('.dialog video').attributes('src')).toMatch(/^blob:/)
  })

  it('says that a frame could not be loaded and still opens the recording', async () => {
    capture.mockRejectedValue(new Error('No video frame'))
    const { view } = await mountPanel('video', [1], 'grid')
    const cell = view.get('.media-tile')
    viewport.setVisible(cell.element, true)
    await settle()
    expect(cell.text()).toBe('Could not load preview')
    await cell.get('button').trigger('click')
    await settle()
    expect(view.find('.dialog video').exists()).toBe(true)
  })

  it('captures at most four frames at once and drops cells that left before their turn', async () => {
    const finish: (() => void)[] = []
    capture.mockImplementation(
      () => new Promise((resolve) => finish.push(() => resolve('data:frame'))),
    )
    const { view } = await mountPanel('video', [1, 2, 3], 'grid')
    const cells = view.findAll('.media-tile').map((cell) => cell.element)
    cells.forEach((cell) => viewport.setVisible(cell, true))
    await settle()
    expect(capture).toHaveBeenCalledTimes(4)
    viewport.setVisible(cells[4]!, false)
    await settle()
    finish.forEach((done) => done())
    await settle()
    expect(capture).toHaveBeenCalledTimes(5)
    finish.forEach((done) => done())
    await settle()
    expect(view.findAll('.media-tile img')).toHaveLength(5)
  })
})
