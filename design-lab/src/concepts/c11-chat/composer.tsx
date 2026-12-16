// ─────────────────────────────────────────────────────────────────────────────
// Concept 11 · Conversational Ledger — the composer
// A real form: Enter submits, chips submit canned honest turns. Replies are
// composed from the seeded data by intents.ts; the honest note under the input
// says so. The 600ms typing pause lives in the root (instant under
// prefers-reduced-motion). The input never disables — focus is never stolen.
// ─────────────────────────────────────────────────────────────────────────────

import { useState, type FormEvent } from 'react'
import { CANNED_TURNS } from './intents'

export function Composer({
  onSubmit,
  busy,
}: {
  onSubmit: (text: string) => void
  busy?: boolean
}) {
  const [value, setValue] = useState('')

  const send = (text: string) => {
    const v = text.trim()
    if (v.length === 0 || busy) return
    onSubmit(v)
    setValue('')
  }

  const onFormSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    send(value)
  }

  return (
    <div className="cl-composer">
      <div className="cl-chips" role="group" aria-label="Suggested turns">
        {CANNED_TURNS.map((c) => (
          <button key={c} type="button" className="cl-chipbtn" onClick={() => send(c)}>
            {c}
          </button>
        ))}
      </div>
      <form className="cl-composer-form" onSubmit={onFormSubmit}>
        <label className="cl-sr" htmlFor="cl-composer-input">
          Message the ledger — your turn in the conversation
        </label>
        <input
          id="cl-composer-input"
          className="cl-input"
          type="text"
          value={value}
          placeholder={busy ? 'The agent is typing…' : 'Ask the ledger…'}
          autoComplete="off"
          onChange={(e) => setValue(e.target.value)}
        />
        <button type="submit" className="cl-send">
          Send
        </button>
      </form>
      <p className="cl-composer-note">
        Replies are composed from seeded data — no model is connected. Mock data, no runtime.
      </p>
    </div>
  )
}
