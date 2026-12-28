import { useState, useRef } from 'react'
import FileUpload from './components/FileUpload'
import ResultDisplay from './components/ResultDisplay'
import { runFiles } from './processing'
import { useLeaveQuestion } from './useLeaveQuestion'
import { useServer } from './useServer'
import { version } from '../package.json'
import type { ResultItem, RunSettings } from './types'

function App() {
  const [results, setResults] = useState<ResultItem[]>([])
  const [isProcessing, setIsProcessing] = useState(false)
  const { state: serverState, hardware } = useServer()
  const run = useRef<AbortController | null>(null) // stops the run that is going on
  const stopping = useRef<Promise<unknown>>(Promise.resolve())
  const lastId = useRef(0)
  const removed = useRef(new Set<number>())
  useLeaveQuestion(results.some(r => r.edited))

  const changeResult = (id: number, changes: Partial<ResultItem>) => {
    setResults(prev => prev.map(r => r.id === id ? { ...r, ...changes } : r))
  }

  /** Takes cards off the page and gives back the memory of their previews. */
  const dropResults = (items: ResultItem[]) => {
    const ids = new Set(items.map(item => item.id))
    for (const { id, fileUrl } of items) {
      removed.current.add(id)
      URL.revokeObjectURL(fileUrl)
    }
    setResults(prev => prev.filter(r => !ids.has(r.id)))
  }

  const handleStart = async (files: File[], settings: RunSettings) => {
    const thisRun = new AbortController()
    run.current = thisRun
    setIsProcessing(true)

    const items = files.map((file): ResultItem => ({
      id: ++lastId.current,
      file,
      fileUrl: URL.createObjectURL(file),
      status: 'pending'
    }))
    // Earlier results stay. Only a card without a result makes room when its file runs again
    dropResults(results.filter(r => r.status !== 'success' && files.includes(r.file)))
    setResults(prev => [...items, ...prev])

    await stopping.current // otherwise the server could stop this run instead of the last one
    await runFiles(items, settings, {
      signal: thisRun.signal,
      isRemoved: id => removed.current.has(id),
      change: changeResult
    })

    if (run.current === thisRun) {
      run.current = null
      setIsProcessing(false)
    }
  }

  const handleStop = () => {
    run.current?.abort()
    run.current = null
    // Vite's dev proxy does not forward client disconnects to the backend,
    // so explicitly ask the server to stop.
    stopping.current = fetch('/api/ocr/cancel', { method: 'POST' }).catch(() => {})
    setResults(prev => prev.map(r =>
      r.status === 'processing' || r.status === 'pending' ? { ...r, status: 'stopped' } : r
    ))
    setIsProcessing(false)
  }

  const handleRemove = (items: ResultItem[]) => {
    const edited = items.filter(item => item.edited).length
    const question = items.length === 1 ? `Remove ${items[0].file.name}?` : `Remove all ${items.length} results?`
    const warning = edited > 0 ? ` You made changes that aren't saved as a file yet${items.length > 1 ? ` (${edited})` : ''}.` : ''
    if ((items.length > 1 || edited > 0) && !window.confirm(question + warning)) return
    dropResults(items)
  }

  return (
    <div className="app">
      <header className="app-header">
        <div className="header-brand">
          <h1>VisionIngest <span style={{ fontSize: '0.5em', opacity: 0.6 }}>v{version}</span></h1>
          <p>Document Parser</p>
        </div>
        
        {hardware?.cuda_available && (
          <div className="hardware-panel">
            <div className="hardware-header">
              <span className="hardware-label">HARDWARE</span>
              <span className="live-indicator">
                <span className="live-dot"></span>
                LIVE
              </span>
            </div>
            <div className="hardware-gpu">{hardware.gpu_name || 'GPU'}</div>
            <div className="hardware-stats">
              <div className="stat-row">
                <span className="stat-label">VRAM</span>
                <div className="stat-bar">
                  <div 
                    className="stat-fill vram" 
                    style={{ width: `${((hardware.vram_used || 0) / (hardware.vram_total || 1)) * 100}%` }}
                  ></div>
                </div>
                <span className="stat-value">
                  {((hardware.vram_used || 0) / 1024).toFixed(1)} / {((hardware.vram_total || 0) / 1024).toFixed(0)} GB
                </span>
              </div>
              {hardware.ram_total && (
                <div className="stat-row">
                  <span className="stat-label">RAM</span>
                  <div className="stat-bar">
                    <div 
                      className="stat-fill ram" 
                      style={{ width: `${((hardware.ram_used || 0) / (hardware.ram_total || 1)) * 100}%` }}
                    ></div>
                  </div>
                  <span className="stat-value">
                    {((hardware.ram_used || 0) / 1024).toFixed(1)} / {((hardware.ram_total || 0) / 1024).toFixed(0)} GB
                  </span>
                </div>
              )}
            </div>
          </div>
        )}
      </header>

      <main className="app-main">
        <div className="panel upload-panel">
          <FileUpload
            onStart={handleStart}
            onStop={handleStop}
            isProcessing={isProcessing}
            serverState={serverState}
          />
        </div>

        <div className="panel results-panel">
          <ResultDisplay results={results} isProcessing={isProcessing} onRemove={handleRemove} onChange={changeResult} />
          {results.length === 0 && (
            <div className="empty-results">
              <p>Upload documents and click Start to begin extraction</p>
            </div>
          )}
        </div>
      </main>
    </div>
  )
}

export default App
