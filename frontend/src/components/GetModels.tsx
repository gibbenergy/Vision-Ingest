import { useEffect, useRef, useState } from 'react'
import { askServer } from '../api'
import Modal from './Modal'

interface Size {
  name: string
  label: string
  bytes: number | null
  fit: 'every' | 'batch' | 'slow' | null
}

interface LibraryModel {
  name: string
  about: string
  downloads: string
  updated: string
  sizes: Size[]
}

interface Download {
  name: string
  state: 'idle' | 'running' | 'finished' | 'failed' | 'stopped'
  problem: string
  done: number
  total: number
}

interface GetModelsProps {
  installed: string[]
  onInstalled: (name: string) => void
}

const FIT = {
  every: 'Fits on your graphics card in every mode.',
  batch: 'Fits on your graphics card in Batch and Low VRAM mode.',
  slow: 'Too large for your graphics card, so it will be slow.'
}

const gb = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(1)} GB`
const reasonOf = (err: unknown) => err instanceof Error ? err.message : String(err)

/** The button that opens Ollama's list of AI models, the list itself, and the progress of a download. */
function GetModels({ installed, onInstalled }: GetModelsProps) {
  const [open, setOpen] = useState(false)
  const [models, setModels] = useState<LibraryModel[] | null>(null)
  const [listProblem, setListProblem] = useState('')
  const [chosen, setChosen] = useState<Size | null>(null)
  const [typed, setTyped] = useState('')
  const [download, setDownload] = useState<Download | null>(null)
  const [problem, setProblem] = useState('')
  const wasRunning = useRef(false)

  const running = download?.state === 'running'
  const wanted = typed.trim() || chosen?.name || ''

  // The server does the download, so it's also followed after the page was closed or reloaded
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>
    let ended = false
    const check = async () => {
      const now: Download | null = await askServer('/api/ollama/download', {}).catch(() => null)
      if (ended) return
      if (now) setDownload(now)
      if (!now) timer = setTimeout(check, 5000) // the server isn't running, or still starting
      else if (now.state === 'running') timer = setTimeout(check, 1000)
    }
    check()
    return () => {
      ended = true
      clearTimeout(timer)
    }
  }, [running])

  useEffect(() => {
    if (!download) return
    if (wasRunning.current && download.state === 'finished') {
      setChosen(null)
      setTyped('')
      setOpen(false)
      onInstalled(download.name)
    }
    wasRunning.current = download.state === 'running'
  }, [download])

  const openList = async () => {
    setOpen(true)
    if (models) return
    setListProblem('')
    try {
      setModels((await askServer('/api/ollama/library', {})).models)
    } catch (err) {
      setListProblem(reasonOf(err))
    }
  }

  const send = async (url: string, body?: object) => {
    setProblem('')
    try {
      setDownload(await askServer(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body ?? {})
      }))
    } catch (err) {
      setProblem(reasonOf(err))
    }
  }

  const percent = download?.total ? Math.floor(download.done / download.total * 100) : 0
  const failed = problem || (download?.state === 'failed' && `${download.name}: ${download.problem}`)

  const progress = running && (
    <div className="download-progress">
      <span>
        Downloading {download.name}: {download.total ? `${percent}% of ${gb(download.total)}` : 'starting...'}
      </span>
      <progress max={100} value={percent} aria-label={`Download of ${download.name}`} />
      <button onClick={() => send('/api/ollama/download/stop')}>Stop download</button>
    </div>
  )

  return (
    <div className="get-models">
      <button className="get-models-open" onClick={openList}>Get more AI models</button>
      {!open && progress}
      {!open && failed && <div className="download-problem" role="alert">{failed}</div>}

      {open && (
        <Modal label="Get AI models" onClose={() => setOpen(false)}>
          <div className="modal-header">
            <h3>Get AI models from Ollama</h3>
            <button className="modal-close" aria-label="Close" onClick={() => setOpen(false)}>×</button>
          </div>

          <div className="library">
            <p className="library-note">
              Popular models that were updated in the past year. The list comes from ollama.com, and nothing about
              your documents is sent. The models run on this computer.
            </p>
            {!models && !listProblem && <p className="library-note">Loading the list...</p>}
            {models && (
              <p className="library-note">
                The colour shows if it fits on your graphics card: <span className="fit-every">green in every mode</span>,{' '}
                <span className="fit-batch">blue in Batch and Low VRAM mode</span>,{' '}
                <span className="fit-slow">orange is too large and will be slow</span>.
              </p>
            )}
            {listProblem && (
              <div className="model-problem" role="alert">
                <span>{listProblem}</span>
                <button onClick={openList}>Try again</button>
              </div>
            )}
            {models?.map(model => (
              <div key={model.name} className="library-model">
                <div className="library-title">
                  <strong>{model.name}</strong>
                  <span>{model.downloads} downloads, updated {model.updated}</span>
                </div>
                <p>{model.about}</p>
                <div className="library-sizes">
                  {model.sizes.map(size => {
                    const have = installed.includes(size.name)
                    return (
                      <button
                        key={size.name}
                        className={`library-size ${size.fit ?? ''}`}
                        aria-pressed={!typed.trim() && chosen?.name === size.name}
                        disabled={have}
                        title={size.fit ? FIT[size.fit] : undefined}
                        onClick={() => { setChosen(size); setTyped('') }}
                      >
                        {size.label} · {have ? 'installed' : size.bytes ? gb(size.bytes) : 'size unknown'}
                      </button>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>

          <div className="library-footer">
            {failed && <div className="download-problem" role="alert">{failed}</div>}
            {progress || (
              <>
                <input
                  type="text"
                  aria-label="Name of another model"
                  placeholder="Or type a name, such as gpt-oss:20b"
                  value={typed}
                  onChange={e => setTyped(e.target.value)}
                />
                <span className="library-choice">
                  {!typed.trim() && chosen && `${chosen.name}. ${chosen.fit ? FIT[chosen.fit] : ''}`}
                </span>
                <button className="save-btn" disabled={!wanted} onClick={() => send('/api/ollama/download', { name: wanted })}>
                  Download{!typed.trim() && chosen?.bytes ? ` ${gb(chosen.bytes)}` : ''}
                </button>
              </>
            )}
          </div>
        </Modal>
      )}
    </div>
  )
}

export default GetModels
