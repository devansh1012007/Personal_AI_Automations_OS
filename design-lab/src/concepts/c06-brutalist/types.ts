// Shared local types for concept 06 mock-interaction state (hoisted to the
// shell so they survive tab switches).

export interface DecisionEntry {
  id: number
  at: string
  action: string
  runId: string
}

export interface Endorsement {
  id: number
  decision: 'approved' | 'changes_requested'
  note: string
  at: string
}
