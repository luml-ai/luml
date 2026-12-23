import { enableAutoUnmount, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import AgentAvatar from '@/components/agents/AgentAvatar.vue'
import AgentList from '@/components/agents/AgentList.vue'
import AgentName from '@/components/agents/AgentName.vue'
import AgentStatus from '@/components/agents/AgentStatus.vue'
import { AGENT_CHARACTERS, AGENT_COLORS, type OrganizationAgent } from '@/lib/api/agents/interfaces'

enableAutoUnmount(afterEach)

const agent: OrganizationAgent = {
  id: 'one',
  organization_id: 'org',
  name: 'Orbie',
  character: 'orbie',
  color: 'blue',
  bucket_secret_id: 'bucket',
  status: 'online',
  level: 'organization',
  owner_id: null,
  owner_name: null,
  permissions: [],
  harness: 'Claude Code',
  llm: null,
  client_version: '0.2.0',
  client_update: null,
  capabilities: {},
  paired_at: '2026-11-02T00:00:00Z',
  last_seen_at: '2026-11-02T00:00:00Z',
  created_at: '2026-11-02T00:00:00Z',
}
const global = { stubs: { RouterLink: RouterLinkStub } }
const sprites = import.meta.glob<string>('/src/components/agents/sprites/*.svg', {
  eager: true,
  import: 'default',
  query: '?url',
})

function sprite(filename: string): string {
  const src = sprites['/src/components/agents/sprites/' + filename]
  if (!src) throw new Error('Missing sprite: ' + filename)
  return src
}

describe('agent identity', () => {
  it('uses the supplied idle artwork for each character and color, including while picking an avatar', async () => {
    const wrapper = mount(AgentAvatar, { props: { agent: 'orbie', size: 72 } })
    for (const character of AGENT_CHARACTERS) {
      for (const color of AGENT_COLORS) {
        await wrapper.setProps({ agent: character, color })
        expect(wrapper.attributes('src')).toBe(sprite(`${character}-${color}-idle.svg`))
        expect(wrapper.attributes('width')).toBe('72')
      }
    }
  })

  it('uses available offline art and preserves the chosen character when none exists', async () => {
    const wrapper = mount(AgentAvatar, {
      props: { agent: 'lumen', color: 'pink', state: 'offline' },
    })
    expect(wrapper.attributes('src')).toBe(sprite('lumen-pink-offline.svg'))
    await wrapper.setProps({ agent: 'orbie', color: 'gold' })
    expect(wrapper.attributes('src')).toBe(sprite('orbie-blue-offline.svg'))
    await wrapper.setProps({ agent: 'glimmer' })
    expect(wrapper.attributes('src')).toBe(sprite('glimmer-gold-idle.svg'))
    expect(wrapper.classes()).toContain('offline-fallback')
  })

  it('renders a plain name or a navigable link and reserves the harness line when not paired', async () => {
    const wrapper = mount(AgentName, { props: { agent }, global })
    expect(wrapper.text()).toBe('Orbie')
    expect(wrapper.findComponent(RouterLinkStub).exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
    expect(wrapper.get('img').attributes('width')).toBe('20')
    await wrapper.setProps({ to: '/agents/one', harness: true })
    expect(wrapper.getComponent(RouterLinkStub).props('to')).toBe('/agents/one')
    expect(wrapper.get('h4').text()).toBe('Orbie')
    expect(wrapper.text()).toContain('Claude Code')
    expect(wrapper.get('img').attributes('width')).toBe('32')

    await wrapper.setProps({
      to: undefined,
      agent: { ...agent, status: 'not_paired', harness: null },
    })
    expect(wrapper.find('.harness').exists()).toBe(true)
    expect(wrapper.get('.harness').text()).toBe('')
    expect(wrapper.get('img').attributes('src')).toBe(sprite('orbie-blue-offline.svg'))
  })
})

describe('agent lists', () => {
  const agents = ['Orbie', 'Codie', 'Glimmer', 'Pixel', 'Nova', 'Sol', 'Iris'].map((name, id) => ({
    ...agent,
    name,
    id: String(id),
  }))

  it('collapses a row to fit and names all hidden agents in the counter', async () => {
    const wrapper = mount(AgentList, { props: { agents }, global })
    expect(wrapper.findAllComponents(AgentName).map((w) => w.text())).toEqual([
      'Orbie',
      'Codie',
      'Glimmer',
    ])
    expect(wrapper.get('.more').text()).toBe('+4')
    expect(wrapper.get('.more').attributes('title')).toBe('Pixel, Nova, Sol, Iris')
    expect(wrapper.findComponent(RouterLinkStub).exists()).toBe(false)
    await wrapper.setProps({ width: 20 })
    expect(wrapper.getComponent(AgentName).text()).toBe('Orbie')
    expect(wrapper.get('.more').text()).toBe('+6')
    await wrapper.setProps({ layout: 'column' })
    expect(wrapper.findAllComponents(AgentName)).toHaveLength(7)
    expect(wrapper.find('.more').exists()).toBe(false)
    await wrapper.setProps({ agents: [] })
    expect(wrapper.text()).toBe('—')
  })

  it('distinguishes agents with the same name by identity and displays their harnesses', () => {
    const wrapper = mount(AgentList, {
      props: {
        agents: [agent, { ...agent, id: 'two', harness: 'Codex' }],
        linkTo: (row: OrganizationAgent) => '/agents/' + row.id,
        layout: 'column',
        harness: true,
      },
      global,
    })
    expect(wrapper.findAllComponents(RouterLinkStub).map((w) => w.props('to'))).toEqual([
      '/agents/one',
      '/agents/two',
    ])
    expect(wrapper.findAll('.harness').map((w) => w.text())).toEqual(['Claude Code', 'Codex'])
  })
})

describe('agent status', () => {
  it.each([
    ['online', 'Online'],
    ['offline', 'Offline'],
    ['not_paired', 'Not paired'],
    ['retired', 'Retired'],
  ] as const)('labels %s in full and compact layouts', async (status, label) => {
    const wrapper = mount(AgentStatus, { props: { status } })
    expect(wrapper.text()).toBe(label)
    await wrapper.setProps({ compact: true })
    expect(wrapper.text()).toBe('')
    expect(wrapper.attributes('aria-label')).toBe(label)
    expect(wrapper.attributes('title')).toBe(label)
  })
})
