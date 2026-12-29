import { TarAttachmentsProvider, urlPreviewBytes } from '@luml/attachments'
import {
  ARCHIVE_CHANGED_STATUS,
  ArchiveChangedError,
  workspaceApi,
} from '@/api/slices/workspace/workspace.api'
import type { ArchiveFile } from '@/api/slices/workspace/workspace.interface'

export async function archiveAttachments(
  props: { path: string; files: ArchiveFile[]; version?: string },
  signal: AbortSignal,
  onChanged: () => void,
) {
  const tar = props.files.find((entry) => entry.name === 'attachments.tar')
  const index = props.files.find((entry) => entry.name === 'attachments.index.json')
  if (!tar && !index) {
    return null
  }
  try {
    if (!tar || !index) throw new Error('The attachment archive or its index is missing.')
    const options = { signal }
    const response = await fetch(
      await workspaceApi.fileUrl(props.path, index.name, props.version),
      options,
    )
    if (response.status === ARCHIVE_CHANGED_STATUS) throw new ArchiveChangedError()
    if (!response.ok) throw new Error(`Could not read the attachment index (${response.status})`)
    const attachmentsIndex = await response.json()
    if (
      !attachmentsIndex ||
      typeof attachmentsIndex !== 'object' ||
      Array.isArray(attachmentsIndex) ||
      Object.values(attachmentsIndex).some(
        (range) =>
          !Array.isArray(range) ||
          range.length !== 2 ||
          !range.every((n) => Number.isSafeInteger(n) && n >= 0) ||
          range[0] + range[1] > tar.size,
      )
    )
      throw new Error('Invalid attachment index')
    // A signed URL expires after an hour: a later read asks for a fresh one.
    const tarUrl = () => workspaceApi.fileUrl(props.path, tar.name, props.version)
    const bytes = await urlPreviewBytes(tarUrl, tar.size, options)
    // A read of a replaced archive is refused; the ticket check tells that from other failures.
    const readRange = async (start: number, end?: number) => {
      try {
        return await bytes.slice(start, end)
      } catch (failure) {
        if (props.version === undefined) throw failure
        const changed = await tarUrl().then(
          () => false,
          (check) => check instanceof ArchiveChangedError,
        )
        if (!changed) throw failure
        onChanged()
        throw new ArchiveChangedError()
      }
    }
    const attachments = new TarAttachmentsProvider({
      // The member endpoint starts at the first byte of the inner tar.
      fileIndex: { [tar.name]: [0, tar.size] },
      attachmentsIndex,
      findAttachmentsIndexPath: () => index.name,
      findAttachmentsTarPath: () => tar.name,
      previewWorkerUrl: `${import.meta.env.BASE_URL}attachment-preview-sw.js`,
      downloader: {
        readRange,
        async getFileFromBucket<T>(entries: Record<string, [number, number]>, name: string) {
          const [start, size] = entries[name]!
          return (await readRange(start, start + size)) as T
        },
      },
    })
    await attachments.init()
    return attachments
  } catch (failure) {
    if (!signal.aborted && failure instanceof ArchiveChangedError) onChanged()
    throw failure
  }
}
