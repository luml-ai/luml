import type { AttachmentContent, FileNode, ModelAttachmentsProvider } from '@luml/attachments'
import type { FileIndex } from '@/lib/api/artifacts/interfaces'

const SKILL_FOLDER = 'skill/'
export const SKILL_ENTRY_FILE = 'SKILL.md'

interface MemberDownloader {
  getFileFromBucket<T>(fileIndex: FileIndex, fileName: string, buffer?: boolean): Promise<T>
}

interface Folder {
  folders: Map<string, Folder>
  files: FileNode[]
}

/** The files of a skill artifact: the members under `skill/`, read by range from the artifact. */
export class SkillFilesProvider implements ModelAttachmentsProvider {
  private readonly tree: FileNode[]

  constructor(
    private readonly fileIndex: FileIndex,
    private readonly downloader: MemberDownloader,
  ) {
    this.tree = buildTree(fileIndex)
  }

  getTree(): FileNode[] {
    return this.tree
  }

  isEmpty(): boolean {
    return this.tree.length === 0
  }

  async getAttachmentContent(path: string): Promise<AttachmentContent> {
    const member = SKILL_FOLDER + path
    const range = Object.prototype.hasOwnProperty.call(this.fileIndex, member)
      ? this.fileIndex[member]
      : undefined
    if (!range) throw new Error(`File not found: ${path}`)
    const size = range[1]
    if (size === 0) return { blob: new Blob([]), size }
    const bytes = await this.downloader.getFileFromBucket<ArrayBuffer>(this.fileIndex, member, true)
    return { blob: new Blob([bytes]), size }
  }
}

function buildTree(fileIndex: FileIndex): FileNode[] {
  const root: Folder = { folders: new Map(), files: [] }
  for (const [member, [, size]] of Object.entries(fileIndex)) {
    if (!member.startsWith(SKILL_FOLDER) || member.endsWith('/')) continue
    const path = member.slice(SKILL_FOLDER.length)
    const parts = path.split('/')
    const name = parts.pop() ?? path
    let folder = root
    for (const folderName of parts) {
      let child = folder.folders.get(folderName)
      if (!child) {
        child = { folders: new Map(), files: [] }
        folder.folders.set(folderName, child)
      }
      folder = child
    }
    folder.files.push({ name, path, type: 'file', size })
  }
  return toNodes(root, true)
}

function toNodes(folder: Folder, isRoot: boolean): FileNode[] {
  const byName = (a: FileNode, b: FileNode) => a.name.localeCompare(b.name)
  const files = [...folder.files].sort(byName)
  const entry = isRoot ? files.filter((file) => file.path === SKILL_ENTRY_FILE) : []
  const folders = [...folder.folders.entries()]
    .map(([name, child]): FileNode => ({ name, type: 'folder', children: toNodes(child, false) }))
    .sort(byName)
  return [...entry, ...folders, ...files.filter((file) => !entry.includes(file))]
}
