// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — the thread rail
// One thread per run plus the two ambient threads. Rows are real buttons with
// aria-current; the list is navigable with Arrow keys as well as Tab. Under
// 1280px the same component renders inside a drawer (scrim + Esc handled by
// the root); under reduced motion nothing animates.
// ─────────────────────────────────────────────────────────────────────────────

import { useRef, type KeyboardEvent } from 'react'
import type { Thread } from './threads'
import { fmtDayShort } from './ui'

export function ThreadRail({
  threads,
  currentId,
  onSelect,
  onClose,
}: {
  threads: Thread[]
  currentId: string
  onSelect: (id: string) => void
  onClose?: () => void
}) {
  const listRef = useRef<HTMLUListElement>(null)

  const ambient = threads.filter((t) => t.kind === 'ambient')
  const runs = threads.filter((t) => t.kind === 'run')

  const onListKeyDown = (e: KeyboardEvent<HTMLUListElement>) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
    e.preventDefault()
    const buttons = listRef.current?.querySelectorAll<HTMLButtonElement>('.cl-thread')
    if (!buttons || buttons.length === 0) return
    const arr = Array.from(buttons)
    const idx = arr.findIndex((b) => b === document.activeElement)
    // From outside the list, ArrowDown enters at the first row.
    const next =
      e.key === 'ArrowDown'
        ? idx < 0 || idx === arr.length - 1
          ? arr[0]
          : arr[idx + 1]
        : idx <= 0
          ? arr[arr.length - 1]
          : arr[idx - 1]
    next.focus()
  }

  const row = (t: Thread) => {
    const selected = t.id === currentId
    return (
      <li key={t.id}>
        <button
          type="button"
          className={`cl-thread${selected ? ' is-current' : ''}`}
          aria-current={selected ? 'true' : undefined}
          onClick={() => {
            onSelect(t.id)
            onClose?.()
          }}
        >
          <span className="cl-thread-top">
            {t.unread > 0 && (
              <>
                <span
                  className={`cl-dot cl-dot--${t.unreadTone}`}
                  title={`${t.unread} unread attention item${t.unread === 1 ? '' : 's'}`}
                />
                <span className="cl-sr">{`${t.unread} unread`}</span>
              </>
            )}
            <span className={`cl-thread-id${t.kind === 'run' ? ' cl-thread-id--mono' : ''}`}>
              {t.title}
            </span>
            <span className={`cl-thread-status cl-thread-status--${t.statusTone}`}>{t.status}</span>
          </span>
          <span className="cl-thread-preview">{t.preview}</span>
          <span className="cl-thread-time">{fmtDayShort(t.lastAt)}</span>
        </button>
      </li>
    )
  }

  return (
    <div className="cl-rail-inner">
      <div className="cl-rail-head">
        <h2 className="cl-rail-title">Threads</h2>
        {onClose != null && (
          <button type="button" className="cl-iconbtn" aria-label="Close threads drawer" onClick={onClose}>
            <span className="cl-x" aria-hidden="true" />
          </button>
        )}
      </div>
      <ul className="cl-threadlist" ref={listRef} onKeyDown={onListKeyDown} aria-label="Threads — one per run, plus ambient threads">
        <li className="cl-rail-group" aria-hidden="true">
          Ambient
        </li>
        {ambient.map(row)}
        <li className="cl-rail-group" aria-hidden="true">
          Runs
        </li>
        {runs.map(row)}
      </ul>
      <p className="cl-rail-foot">
        {runs.length} runs · seeded ledger
        <br />
        mock data, no runtime connected
      </p>
    </div>
  )
}
