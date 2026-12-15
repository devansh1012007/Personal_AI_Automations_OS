import { Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useParams } from 'react-router-dom'
import Gallery from './gallery/Gallery'
import Compare from './gallery/Compare'
import { conceptBySlug } from './concepts/registry'

function ConceptHost() {
  const { slug } = useParams<{ slug: string }>()
  const meta = slug ? conceptBySlug(slug) : undefined
  if (!meta) {
    return (
      <div style={{ padding: 48, fontFamily: 'monospace' }}>
        <h1>404 — no such concept</h1>
        <p>
          <a href="/design-lab">← Back to the Design Lab</a>
        </p>
      </div>
    )
  }
  const Concept = meta.component
  return (
    <Suspense fallback={<div style={{ height: '100vh' }} />}>
      <Concept />
    </Suspense>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Navigate to="/design-lab" replace />} />
        <Route path="/design-lab" element={<Gallery />} />
        <Route path="/design-lab/compare" element={<Compare />} />
        <Route path="/design-lab/:slug" element={<ConceptHost />} />
        <Route path="*" element={<Navigate to="/design-lab" replace />} />
      </Routes>
    </BrowserRouter>
  )
}
