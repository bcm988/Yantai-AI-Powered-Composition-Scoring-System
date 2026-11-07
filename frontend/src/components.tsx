import { useEffect, useRef, type ReactNode } from 'react'
import { LoaderCircle, X } from 'lucide-react'
import { isActive, statusLabels, type Status } from './types'

export function Badge({ status }: { status: Status }) {
  return <span className={`badge badge-${status}`}>{isActive(status) && <LoaderCircle size={12} className="spin" />}{statusLabels[status]}</span>
}

export function Modal({ title, children, close, wide = false }: { title: string; children: ReactNode; close: () => void; wide?: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal(); const element = dialog.current; return () => element?.close() }, [])
  return <dialog ref={dialog} className={wide ? 'modal modal-wide' : 'modal'} onCancel={event => { event.preventDefault(); close() }} onClick={event => { if (event.target === dialog.current) close() }} aria-labelledby="modal-title">
    <div className="modal-header"><h2 id="modal-title">{title}</h2><button className="icon-button" aria-label="关闭" onClick={close}><X size={20} /></button></div>
    {children}
  </dialog>
}

export function Empty({ icon, title, description, children }: { icon: ReactNode; title: string; description: string; children?: ReactNode }) {
  return <div className="empty"><div className="empty-icon">{icon}</div><h3>{title}</h3><p>{description}</p>{children}</div>
}

export function formatTime(value: string | null) { return value ? new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }) : '—' }

export function Toast({ message, close }: { message: { text: string; error: boolean }; close: () => void }) {
  const element = useRef<HTMLDivElement>(null)
  useEffect(() => { element.current?.showPopover?.() }, [message])
  return <div ref={element} popover="manual" className={`toast ${message.error ? 'toast-error' : ''}`} role={message.error ? 'alert' : 'status'}><span>{message.text}</span><button className="icon-button" aria-label="关闭提示" onClick={close}><X size={16} /></button></div>
}
