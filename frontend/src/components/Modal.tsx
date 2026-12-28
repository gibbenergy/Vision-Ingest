import { useLayoutEffect, useRef } from 'react'
import type { ReactNode } from 'react'

interface ModalProps {
  label: string
  wide?: boolean
  onClose: () => void // you want to leave: Escape, or a click beside the window
  children: ReactNode
}

/**
 * A window over the page. It's a real <dialog>, so the keyboard can't reach the page behind it,
 * and the browser puts you back on the button you came from when it closes.
 */
function Modal({ label, wide, onClose, children }: ModalProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const pressedBeside = useRef(false)

  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])

  return (
    <dialog
      ref={dialog}
      className={`modal ${wide ? 'wide' : ''}`}
      aria-label={label}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.preventDefault() // otherwise the browser closes it without asking about changes
        onClose()
      }}
      onCancel={(e) => { e.preventDefault(); onClose() }}
      // Selecting text and letting go beside the window must not close it
      onMouseDown={(e) => { pressedBeside.current = e.target === e.currentTarget }}
      onClick={(e) => { if (pressedBeside.current && e.target === e.currentTarget) onClose() }}
    >
      {children}
    </dialog>
  )
}

export default Modal
