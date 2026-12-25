import { describe, expect, it } from 'vitest'
import { WorkspaceRefusedError } from '@/api/slices/workspace/workspace.api'
import { operationError } from '../folder/operations'

describe('operationError', () => {
  it('says what a refusal means for a protected folder and for the experiment store', () => {
    const message = (kind: string) =>
      (operationError(new WorkspaceRefusedError('refused', kind)) as Error).message
    expect(message('Protected')).toBe('This directory is protected.')
    expect(message('StoreProtected')).toBe('Files in the experiment store cannot be changed here.')
  })
})
