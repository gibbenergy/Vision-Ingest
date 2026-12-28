import { useState } from 'react'
import ResultEditor from './ResultEditor'
import type { ResultItem } from '../types'

interface ResultDisplayProps {
  results: ResultItem[]
  isProcessing: boolean
  onRemove: (items: ResultItem[]) => void
  onChange: (id: number, changes: Partial<ResultItem>) => void
}

const ICONS = { pending: '...', processing: <span className="spinner"></span>, success: 'OK', error: '!', stopped: '–' }

function ResultDisplay({ results, isProcessing, onRemove, onChange }: ResultDisplayProps) {
  const [openId, setOpenId] = useState<number | null>(null)
  const open = results.find(r => r.id === openId)

  if (results.length === 0) return null

  return (
    <>
      <div className="results-container">
        <div className="results-header">
          <h3>Results ({results.filter(r => r.status === 'success').length}/{results.length})</h3>
          {!isProcessing && <button className="results-clear" onClick={() => onRemove(results)}>Remove all</button>}
        </div>
        <div className="results-grid">
          {results.map(result => {
            const { name } = result.file
            const content = (
              <>
                <span className={`result-icon status-${result.status}`}>{ICONS[result.status]}</span>
                <span className="result-name" title={name}>{name.length > 12 ? name.slice(0, 9) + '...' : name}</span>
                {result.status === 'error' && <span className="result-error" role="alert">{result.error}</span>}
                {result.status === 'stopped' && <span className="result-note">Stopped</span>}
                {result.edited && <span className="result-note">Not saved</span>}
                {result.processingTime !== undefined && (
                  <span className="result-time">{(result.processingTime / 1000).toFixed(1)}s</span>
                )}
              </>
            )
            return (
              <div key={result.id} className={`result-card status-${result.status}`}>
                {result.status === 'success' ? (
                  <button
                    className="result-content"
                    aria-label={`Open ${name}${result.edited ? ', not saved' : ''}`}
                    onClick={() => setOpenId(result.id)}
                  >
                    {content}
                  </button>
                ) : (
                  <div className="result-content">{content}</div>
                )}
                <button
                  className="result-remove"
                  onClick={() => onRemove([result])}
                  title="Remove result"
                  aria-label={`Remove result of ${name}`}
                >
                  ×
                </button>
              </div>
            )
          })}
        </div>
      </div>

      {open && (
        <ResultEditor
          key={open.id}
          result={open}
          onChange={changes => onChange(open.id, changes)}
          onClose={() => setOpenId(null)}
        />
      )}
    </>
  )
}

export default ResultDisplay
