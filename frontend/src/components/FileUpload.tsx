import { useState, useEffect, DragEvent } from 'react'
import { HelpCircle, Zap, Layers, MemoryStick } from 'lucide-react'
import GetModels from './GetModels'
import { askServer } from '../api'
import type { ProcessingMode, RunSettings } from '../types'
import type { ServerState } from '../useServer'

interface OllamaModel {
  name: string
  size: number
  modified: string
}

interface Template {
  id: string
  name: string
  category: string
}

interface TemplateCategories {
  [category: string]: { id: string; name: string }[]
}

interface FileUploadProps {
  onStart: (files: File[], settings: RunSettings) => void
  onStop: () => void
  isProcessing: boolean
  serverState: ServerState
}

const MAX_FILE_MB = 10 // the server has the same limit: max_file_size in backend/config.py

const PROCESSING_MODES = [
  {
    id: 'performance' as ProcessingMode,
    name: 'Performance',
    icon: Zap,
    color: '#00ff88',
    description: 'Both vision and language models stay in VRAM. Fastest, but needs about 4 GB of VRAM more than the language model alone.',
    short: 'Max speed, high VRAM'
  },
  {
    id: 'batch' as ProcessingMode,
    name: 'Batch',
    icon: Layers,
    color: '#00d9ff',
    description: 'Process all files with vision model first, then parse all with language model. Good balance for multiple files.',
    short: 'OCR all, then parse all'
  },
  {
    id: 'lowvram' as ProcessingMode,
    name: 'Low VRAM',
    icon: MemoryStick,
    color: '#ff9f43',
    description: 'Unload vision model after each file before language model parsing. Slowest, but works with 8 GB of VRAM and a small language model.',
    short: 'Unload after each file'
  }
]

const SERVER_MESSAGES: Partial<Record<ServerState, string>> = {
  connecting: 'Connecting to the server...',
  silent: "The server isn't answering. Its window \"VisionIngest - Backend\" may show why.",
  loading: 'Loading the OCR model. You can already choose your files...',
  failed: 'The OCR model couldn\'t be loaded. The window "VisionIngest - Backend" shows why.'
}

function FileUpload({ onStart, onStop, isProcessing, serverState }: FileUploadProps) {
  const [isDragging, setIsDragging] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [tooLarge, setTooLarge] = useState<string[]>([])
  const [models, setModels] = useState<OllamaModel[]>([])
  const [templates, setTemplates] = useState<Template[]>([])
  const [categories, setCategories] = useState<TemplateCategories>({})
  const [selectedModel, setSelectedModel] = useState<string>('gpt-oss:latest')
  const [selectedTemplate, setSelectedTemplate] = useState<string>('resume')
  const [contextWindow, setContextWindow] = useState<number>(8192)
  const [processingMode, setProcessingMode] = useState<ProcessingMode>('performance')
  const [loadingModels, setLoadingModels] = useState(true)
  const [modelProblem, setModelProblem] = useState('')
  const [loadingTemplates, setLoadingTemplates] = useState(true)
  const answers = serverState !== 'connecting' && serverState !== 'silent'

  const loadModels = async (select = selectedModel) => {
    setLoadingModels(true)
    try {
      const data = await askServer('/api/ollama/models', {})
      setModels(data.models)
      if (data.models.length > 0) {
        const names: string[] = data.models.map((m: OllamaModel) => m.name)
        // Ollama adds ":latest" to a name without a size
        setSelectedModel(names.find(name => name === select || name === `${select}:latest`) ?? names[0])
        setModelProblem('')
      } else if (data.status === 'success') {
        setModelProblem('Ollama has no AI models yet. Choose one with "Get more AI models".')
      } else {
        setModelProblem("Ollama isn't running. Start it first.")
      }
    } catch (err) {
      setModelProblem((err as Error).message)
    }
    setLoadingModels(false)
  }

  const loadTemplates = async () => {
    const data = await askServer('/api/templates', {}).catch(() => null)
    if (!data) return // the server just stopped. This runs again when it's back
    setTemplates(data.templates)
    setCategories(data.categories)
    // Stay on Resume, unless its template isn't there
    const ids: string[] = data.templates.map((t: Template) => t.id)
    setSelectedTemplate(chosen => ids.includes(chosen) ? chosen : ids[0] ?? chosen)
    setLoadingTemplates(false)
  }

  // Fill the menus as soon as the server answers, and again after it was closed and started again
  useEffect(() => {
    if (!answers) return
    loadModels()
    loadTemplates()
  }, [answers])

  const isValidFile = (file: File) => {
    const allowedTypes = ['application/pdf', 'image/png', 'image/jpeg', 'image/webp']
    return allowedTypes.includes(file.type) || file.name.match(/\.(pdf|png|jpg|jpeg|webp)$/i)
  }

  const isDuplicate = (file: File, existingFiles: File[]) => {
    return existingFiles.some(f => f.name === file.name && f.size === file.size)
  }

  const addFiles = (added: FileList) => {
    const valid = Array.from(added).filter(isValidFile)
    const fits = (file: File) => file.size <= MAX_FILE_MB * 1024 * 1024
    setTooLarge(valid.filter(f => !fits(f)).map(f => f.name))
    setFiles(prev => [...prev, ...valid.filter(f => fits(f) && !isDuplicate(f, prev))])
  }

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(false)
    addFiles(e.dataTransfer.files)
  }

  const handleFileInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) addFiles(e.target.files)
    e.target.value = ''
  }

  const removeFile = (index: number) => {
    setFiles(prev => prev.filter((_, i) => i !== index))
  }

  const getFileIcon = (file: File) => {
    if (file.type === 'application/pdf') return 'PDF'
    if (file.type.startsWith('image/')) return 'IMG'
    return 'DOC'
  }

  const handleStartStop = () => {
    if (isProcessing) {
      onStop()
    } else if (files.length > 0) {
      onStart(files, { model: selectedModel, template: selectedTemplate, contextWindow, mode: processingMode })
    }
  }

  return (
    <div className="upload-container">
      <h2>Upload Documents</h2>

      {serverState !== 'ready' && (
        <div className={`backend-loading-banner ${serverState}`} role="status">
          {(serverState === 'connecting' || serverState === 'loading') && <div className="loading-spinner" />}
          <span>{SERVER_MESSAGES[serverState]}</span>
        </div>
      )}

      <div className="selectors-row">
        <div className="selector">
          <label htmlFor="document-type">Document Type:</label>
          <select
            id="document-type"
            value={selectedTemplate}
            onChange={(e) => setSelectedTemplate(e.target.value)}
            disabled={isProcessing || loadingTemplates}
          >
            {loadingTemplates ? (
              <option>Loading...</option>
            ) : Object.keys(categories).length > 0 ? (
              Object.entries(categories).map(([category, items]) => (
                <optgroup key={category} label={category}>
                  {items.map((t) => (
                    <option key={t.id} value={t.id}>{t.name}</option>
                  ))}
                </optgroup>
              ))
            ) : (
              templates.map((t) => (
                <option key={t.id} value={t.id}>{t.name}</option>
              ))
            )}
          </select>
        </div>

        <div className="selector">
          <label htmlFor="llm-model">LLM Model:</label>
          <select
            id="llm-model"
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            disabled={isProcessing || loadingModels}
          >
            {loadingModels ? (
              <option>Loading...</option>
            ) : (
              models.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.name} ({(m.size / 1024 / 1024 / 1024).toFixed(1)}GB)
                </option>
              ))
            )}
          </select>
          <GetModels installed={models.map(m => m.name)} onInstalled={loadModels} />
        </div>
      </div>

      {!loadingModels && modelProblem && (
        <div className="model-problem" role="alert">
          <span>{modelProblem}</span>
          <button onClick={() => loadModels()}>Retry</button>
        </div>
      )}

      <div className="selectors-row single">
        <div className="selector">
          <label htmlFor="context-window">Context Window (tokens):</label>
          <select
            id="context-window"
            aria-describedby="context-window-help"
            value={contextWindow}
            onChange={(e) => setContextWindow(Number(e.target.value))}
            disabled={isProcessing}
          >
            <option value={4096}>4K (4,096)</option>
            <option value={8192}>8K (8,192)</option>
            <option value={16384}>16K (16,384)</option>
            <option value={32768}>32K (32,768)</option>
            <option value={65536}>64K (65,536)</option>
            <option value={131072}>128K (131,072)</option>
          </select>
          <p className="selector-help" id="context-window-help">
            Has to hold the whole document and the answer. A larger one needs more graphics memory.
          </p>
        </div>
      </div>

      <div className="processing-mode-section">
        <div className="mode-header">
          <span id="mode-label">Processing Mode</span>
          <div className="mode-tooltip-trigger">
            <HelpCircle size={14} />
            <div className="mode-tooltip" id="mode-help">
              Choose how to manage GPU memory during processing. Performance mode is fastest but needs more VRAM.
            </div>
          </div>
        </div>
        
        <div className="mode-options" role="group" aria-labelledby="mode-label" aria-describedby="mode-help">
          {PROCESSING_MODES.map((mode) => {
            const Icon = mode.icon
            const isSelected = processingMode === mode.id
            return (
              <div key={mode.id} className="mode-choice">
                <button
                  className={`mode-option ${isSelected ? 'selected' : ''}`}
                  aria-pressed={isSelected}
                  aria-describedby={`mode-${mode.id}`}
                  disabled={isProcessing}
                  onClick={() => setProcessingMode(mode.id)}
                  style={{ borderColor: isSelected ? mode.color : undefined }}
                >
                  <span className="mode-icon" style={{ color: mode.color }}>
                    <Icon size={20} />
                  </span>
                  <span className="mode-info">
                    <span className="mode-name">{mode.name}</span>
                    <span className="mode-short">{mode.short}</span>
                  </span>
                  <span className="mode-help">
                    <HelpCircle size={14} />
                  </span>
                </button>
                <div className="mode-description" id={`mode-${mode.id}`}>{mode.description}</div>
              </div>
            )
          })}
        </div>
      </div>

      <div
        className={`drop-zone ${isDragging ? 'dragging' : ''}`}
        onDrop={handleDrop}
        onDragOver={(e) => { e.preventDefault(); setIsDragging(true) }}
        onDragLeave={() => setIsDragging(false)}
        onClick={() => !isProcessing && document.getElementById('file-input')?.click()}
      >
        <input
          id="file-input"
          type="file"
          accept=".pdf,.png,.jpg,.jpeg,.webp"
          onChange={handleFileInput}
          disabled={isProcessing}
          multiple
          style={{ display: 'none' }}
        />
        
        {files.length === 0 ? (
          // A click goes on to the drop zone around it, which opens the file window
          <button className="drop-placeholder" disabled={isProcessing}>
            <span className="drop-icon" aria-hidden="true">+</span>
            <span className="drop-title">Drop files here or click to browse</span>
            <span className="drop-limits">PDF, PNG, JPG, WebP (max {MAX_FILE_MB} MB each)</span>
          </button>
        ) : (
          <div className="file-grid">
            {files.map((file, index) => (
              <div key={index} className="file-card">
                <button 
                  className="file-remove" 
                  onClick={(e) => { e.stopPropagation(); removeFile(index) }}
                  disabled={isProcessing}
                  aria-label={`Remove ${file.name}`}
                >
                  ×
                </button>
                <div className="file-icon">{getFileIcon(file)}</div>
                <div className="file-name" title={file.name}>
                  {file.name.length > 15 ? file.name.slice(0, 12) + '...' : file.name}
                </div>
              </div>
            ))}
            <button className="file-card add-more" disabled={isProcessing}>
              <span className="file-icon" aria-hidden="true">+</span>
              <span className="file-name">Add more</span>
            </button>
          </div>
        )}
      </div>

      {tooLarge.length > 0 && (
        <p className="file-warning" role="alert">
          Not added, because the limit is {MAX_FILE_MB} MB per file: {tooLarge.join(', ')}
        </p>
      )}

      <button
        className={`action-btn ${isProcessing ? 'stop' : 'start'}`}
        onClick={handleStartStop}
        disabled={!isProcessing && (files.length === 0 || models.length === 0)}
      >
        {isProcessing ? 'Stop' : 'Start Processing'}
      </button>
    </div>
  )
}

export default FileUpload
