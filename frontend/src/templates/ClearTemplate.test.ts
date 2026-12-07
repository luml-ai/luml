import { describe, expect, it, vi } from 'vitest'
import { h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import ClearTemplate from './ClearTemplate.vue'

const headerSizes = ref({ width: 0, height: 0 })

vi.mock('@/hooks/useLayout', () => ({ useLayout: () => ({ headerSizes }) }))
vi.mock('@/components/layout/LayoutHeader.vue', () => ({ default: { render: () => null } }))

function mountTemplate() {
  return mount(ClearTemplate, {
    slots: { default: () => h('section', { class: 'content' }, 'page') },
  })
}

describe('ClearTemplate', () => {
  it('keeps the default header offset before the header is measured', () => {
    headerSizes.value = { width: 0, height: 0 }
    const wrapper = mountTemplate()

    expect(wrapper.get('.wrapper').attributes('style')).toBeUndefined()
    expect(wrapper.get('main .content').text()).toBe('page')
  })

  it('offsets the page by the measured header height', async () => {
    headerSizes.value = { width: 0, height: 0 }
    const wrapper = mountTemplate()

    headerSizes.value = { width: 390, height: 106 }
    await nextTick()

    expect(wrapper.get('.wrapper').attributes('style')).toBe('--clear-header-height: 106px;')
  })
})
