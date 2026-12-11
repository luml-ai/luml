import { describe, expect, it, vi } from 'vitest'
import type { FileIndex } from '@/lib/api/artifacts/interfaces'
import { SkillFilesProvider } from '../SkillFilesProvider'

const fileIndex: FileIndex = {
  'manifest.json': [512, 300],
  'meta-1.json': [1024, 40],
  'skill/references/terms.md': [1536, 20],
  'skill/scripts/check_leakage.py': [2048, 298],
  'skill/agents/openai.yaml': [2560, 30],
  'skill/assets/Logo final.png': [3072, 5],
  'skill/SKILL.md': [3584, 412],
  'skill/.env.example': [4096, 0],
  'skill/README.md': [4608, 10],
}

function provider(getFileFromBucket = vi.fn()) {
  return new SkillFilesProvider(fileIndex, { getFileFromBucket })
}

describe('SkillFilesProvider', () => {
  it('lists only the members under skill/, SKILL.md first, then folders, then files', () => {
    const tree = provider().getTree()
    expect(tree.map((node) => node.name)).toEqual([
      'SKILL.md',
      'agents',
      'assets',
      'references',
      'scripts',
      '.env.example',
      'README.md',
    ])
    expect(tree[0]).toEqual({ name: 'SKILL.md', path: 'SKILL.md', type: 'file', size: 412 })
    expect(tree.find((node) => node.name === 'assets')?.children).toEqual([
      { name: 'Logo final.png', path: 'assets/Logo final.png', type: 'file', size: 5 },
    ])
  })

  it('reads a file by its range in the artifact', async () => {
    const bytes = new TextEncoder().encode('print').buffer
    const getFileFromBucket = vi.fn().mockResolvedValue(bytes)

    const content = await provider(getFileFromBucket).getAttachmentContent('assets/Logo final.png')

    expect(getFileFromBucket).toHaveBeenCalledWith(fileIndex, 'skill/assets/Logo final.png', true)
    expect(content.size).toBe(5)
    expect(content.blob.size).toBe(5)
  })

  it('returns an empty file without a download', async () => {
    const getFileFromBucket = vi.fn()
    const content = await provider(getFileFromBucket).getAttachmentContent('.env.example')
    expect(content.size).toBe(0)
    expect(getFileFromBucket).not.toHaveBeenCalled()
  })

  it('refuses a path that is not a file of the skill', async () => {
    const files = provider()
    await expect(files.getAttachmentContent('../manifest.json')).rejects.toThrow('File not found')
    await expect(files.getAttachmentContent('constructor')).rejects.toThrow('File not found')
  })

  it('is empty for an artifact with no skill folder', () => {
    const files = new SkillFilesProvider(
      { 'manifest.json': [0, 10] },
      { getFileFromBucket: vi.fn() },
    )
    expect(files.isEmpty()).toBe(true)
  })
})
