import { useState, useRef, useCallback, useEffect } from 'react'
import Modal from './Modal'
import type { ResultItem } from '../types'
import { useLeaveQuestion } from '../useLeaveQuestion'

interface ResultEditorProps {
  result: ResultItem
  onChange: (changes: Partial<ResultItem>) => void
  onClose: () => void
}

/** The window with the original file next to its JSON, which you can correct there. */
function ResultEditor({ result, onChange, onClose }: ResultEditorProps) {
  const [showRaw, setShowRaw] = useState(false)

  // Editing state
  const [editedJson, setEditedJson] = useState(result.json ?? '')
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [hasChanges, setHasChanges] = useState(false)
  useLeaveQuestion(hasChanges)

  // Zoom/pan state
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [isPanning, setIsPanning] = useState(false)
  const [panStart, setPanStart] = useState({ x: 0, y: 0 })
  const previewRef = useRef<HTMLDivElement>(null)

  // Start in the text, not on the first button
  const editorRef = useRef<HTMLTextAreaElement>(null)
  useEffect(() => editorRef.current?.focus(), [])

  const { name } = result.file
  const isPdf = name.toLowerCase().endsWith('.pdf')

  // The wheel only zooms. React's onWheel can't stop the page from scrolling as well, so it's added here
  useEffect(() => {
    const preview = previewRef.current
    if (!preview) return
    const zoomWithWheel = (e: WheelEvent) => {
      e.preventDefault()
      const delta = e.deltaY > 0 ? 0.9 : 1.1
      setZoom(z => Math.max(0.25, Math.min(5, z * delta)))
    }
    preview.addEventListener('wheel', zoomWithWheel, { passive: false })
    return () => preview.removeEventListener('wheel', zoomWithWheel)
  }, [])

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    if (e.button === 0) {
      setIsPanning(true)
      setPanStart({ x: e.clientX - pan.x, y: e.clientY - pan.y })
    }
  }, [pan])

  const handleMouseMove = useCallback((e: React.MouseEvent) => {
    if (isPanning) {
      setPan({ x: e.clientX - panStart.x, y: e.clientY - panStart.y })
    }
  }, [isPanning, panStart])

  const handleMouseUp = useCallback(() => {
    setIsPanning(false)
  }, [])

  const handleArrows = (e: React.KeyboardEvent) => {
    const step = { ArrowLeft: [50, 0], ArrowRight: [-50, 0], ArrowUp: [0, 50], ArrowDown: [0, -50] }[e.key]
    if (!step) return
    e.preventDefault()
    setPan(({ x, y }) => ({ x: x + step[0], y: y + step[1] }))
  }

  const resetView = useCallback(() => {
    setZoom(1)
    setPan({ x: 0, y: 0 })
  }, [])

  const handleClose = () => {
    if (hasChanges && !window.confirm('Close without applying your changes? They will be lost.')) return
    onClose()
  }

  /** Saves exactly the text in the editor, as a file. */
  const handleSaveJson = () => {
    const blob = new Blob([editedJson], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = name.replace(/\.[^/.]+$/, '') + '_parsed.json'
    a.click()
    URL.revokeObjectURL(url)
    onChange({ json: editedJson, edited: false })
    setHasChanges(false)
  }

  const handleJsonChange = (value: string) => {
    setEditedJson(value)
    setHasChanges(true)
    try {
      JSON.parse(value)
      setJsonError(null)
    } catch (e) {
      setJsonError((e as Error).message)
    }
  }

  const handleApplyChanges = () => {
    onChange({ json: editedJson, edited: true })
    setHasChanges(false)
  }

  return (
    <Modal label={name} wide onClose={handleClose}>
      <div className="modal-header">
        <h3>{name}</h3>
        <div className="modal-actions">
          <button
            className="save-btn"
            onClick={handleSaveJson}
            disabled={!!jsonError}
            title={jsonError ? 'The JSON has a mistake in it' : 'Save this text as a file'}
          >
            Save JSON
          </button>
          <button className="modal-close" aria-label="Close" onClick={handleClose}>×</button>
        </div>
      </div>

      <div className="compare-container">
        <div className="compare-column">
          <div className="compare-header">
            Original File
            {!isPdf && (
              <div className="zoom-controls">
                <button onClick={() => setZoom(z => Math.min(5, z * 1.2))} title="Zoom in" aria-label="Zoom in">+</button>
                <span>{Math.round(zoom * 100)}%</span>
                <button onClick={() => setZoom(z => Math.max(0.25, z / 1.2))} title="Zoom out" aria-label="Zoom out">-</button>
                <button onClick={resetView} title="Reset" aria-label="Reset the picture">R</button>
              </div>
            )}
          </div>
          {isPdf ? (
            <embed
              src={result.fileUrl + '#toolbar=1&navpanes=1&scrollbar=1&view=FitH'}
              type="application/pdf"
              className="pdf-embed"
              title="PDF Preview"
            />
          ) : (
            <div
              className="compare-content zoomable"
              ref={previewRef}
              tabIndex={0}
              role="group"
              aria-label="Original picture. The arrow keys move it."
              onKeyDown={handleArrows}
              onMouseDown={handleMouseDown}
              onMouseMove={handleMouseMove}
              onMouseUp={handleMouseUp}
              onMouseLeave={handleMouseUp}
              style={{ cursor: isPanning ? 'grabbing' : 'grab' }}
            >
              <img
                src={result.fileUrl}
                alt="Original"
                className="preview-image"
                style={{
                  transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                  transformOrigin: 'center center'
                }}
                draggable={false}
              />
            </div>
          )}
        </div>

        <div className="compare-column">
          <div className="compare-header">
            Parsed JSON (Editable)
            {hasChanges && (
              <button
                className="apply-btn"
                onClick={handleApplyChanges}
                disabled={!!jsonError}
                title="Apply changes"
              >
                Apply
              </button>
            )}
          </div>
          <div className="compare-content">
            <textarea
              ref={editorRef}
              aria-label="Parsed JSON"
              className={`json-editor ${jsonError ? 'has-error' : ''}`}
              value={editedJson}
              onChange={(e) => handleJsonChange(e.target.value)}
              spellCheck={false}
            />
            {jsonError && (
              <div className="json-error">Invalid JSON: {jsonError}</div>
            )}
          </div>
        </div>
      </div>

      <div className="raw-section">
        <button
          className="raw-toggle"
          aria-expanded={showRaw}
          onClick={() => setShowRaw(!showRaw)}
        >
          {showRaw ? 'Hide' : 'Show'} Raw Markdown
        </button>
        {showRaw && (
          <pre className="code-block raw-text">
            {result.rawMarkdown || 'No raw output available'}
          </pre>
        )}
      </div>

      <div className="modal-footer">
        <button
          className="copy-btn"
          onClick={() => {
            navigator.clipboard.writeText(editedJson)
          }}
        >
          Copy JSON
        </button>
      </div>
    </Modal>
  )
}

export default ResultEditor
