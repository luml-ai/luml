import type { MediaKind } from '@/metric-buckets/types'

export type EvalMedia = {
  _media: { kind: MediaKind; file_path: string; size: number }
}

const extensions = {
  image: /\.(png|jpe?g|gif|webp)$/i,
  audio: /\.(wav|mp3|ogg)$/i,
  video: /\.(mp4|webm|ogv)$/i,
}

export function isEvalMedia(value: unknown, column?: string): value is EvalMedia {
  if (column && !/^(inputs|outputs|refs)\./.test(column)) return false
  if (!value || typeof value !== 'object' || !('_media' in value)) return false
  const media = value._media as Partial<EvalMedia['_media']> | null
  return (
    !!media &&
    (media.kind === 'image' || media.kind === 'audio' || media.kind === 'video') &&
    typeof media.file_path === 'string' &&
    /^_media\/evals\/[\w.-]+$/.test(media.file_path) &&
    extensions[media.kind].test(media.file_path) &&
    typeof media.size === 'number' &&
    Number.isSafeInteger(media.size) &&
    media.size >= 0
  )
}
