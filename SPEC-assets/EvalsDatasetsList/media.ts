// A cell of the evals table that holds logged media instead of text (product:PROP-005 B-33).
// The names are a suggestion for the spec, not a contract.
export type AudioCell = { audio: true }
export type ImageCell = { image: string }
export type VideoCell = { video: true }

/** The opened preview of an image or video cell: `title` names the row and the column. */
export type MediaPreview = { title: string; fileName: string; image?: string; video?: true }

export function isAudioCell(cell: unknown): cell is AudioCell {
  return typeof cell === 'object' && cell !== null && 'audio' in cell
}

export function isImageCell(cell: unknown): cell is ImageCell {
  return typeof cell === 'object' && cell !== null && 'image' in cell
}

export function isVideoCell(cell: unknown): cell is VideoCell {
  return typeof cell === 'object' && cell !== null && 'video' in cell
}
