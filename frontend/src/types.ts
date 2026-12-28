export type ProcessingMode = 'performance' | 'batch' | 'lowvram'

/** What you chose for a run. */
export interface RunSettings {
  model: string
  template: string
  contextWindow: number
  mode: ProcessingMode
}

/** One file of a run, shown as a card. */
export interface ResultItem {
  id: number // its own number, because its place in the list can change during a run
  file: File
  fileUrl: string // for the preview
  status: 'pending' | 'processing' | 'success' | 'error' | 'stopped'
  rawMarkdown?: string
  json?: string // the text in the editor, and exactly what Save writes
  edited?: boolean // you corrected the JSON and haven't saved it as a file yet
  error?: string
  processingTime?: number
}
