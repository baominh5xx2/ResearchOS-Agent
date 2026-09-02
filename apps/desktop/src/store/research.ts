import { atom } from 'nanostores'

import type { ResearchEvent, ResearchProjectView } from '@/api/research'

/**
 * Project-scoped research state.
 * Keyed by canonical project_id (string). The store holds the canonical
 * Research DB projection for each project the UI has loaded.
 *
 * Single atom holding a record keyed by project_id keeps the nanostore simple
 * and deterministic; callers select via $researchProject.get()[projectId].
 */
export const $researchProject = atom<Record<string, ResearchProjectView>>({})

/**
 * Convenience atom for the currently active research project view.
 * Null when no project is selected. This mirrors the active project
 * derived from routing / project scope; kept separate so tabbed Inspector
 * can be prop-driven (read-only) while live store stays canonical.
 */
export const $activeResearchProject = atom<ResearchProjectView | null>(null)

/**
 * Apply a research event to the project-scoped store.
 * Events are append-only; projection rebuild is deterministic from event log.
 * This function mutates only the projection for event.project_id, never global state.
 */
export function applyResearchEvent(event: ResearchEvent): void {
  if (!event || !event.project_id) return

  const current = $researchProject.get()
  const existing = current[event.project_id]

  // If no existing view for this project, create a minimal stub then apply
  let nextView: ResearchProjectView
  if (!existing) {
    nextView = {
      project_id: event.project_id,
      research_question: '',
      current_activity: null,
      budget_warning: null,
      overview: { summary: '' },
      literature: [],
      hypotheses: [],
      experiments: [],
      evidence: [],
      paper: { title: '', sections: [] },
    }
  } else {
    // Deep-ish copy to preserve immutability for nanostore subscribers
    nextView = {
      ...existing,
      overview: existing.overview ? { ...existing.overview } : null,
      literature: [...existing.literature],
      hypotheses: [...existing.hypotheses],
      experiments: [...existing.experiments],
      evidence: [...existing.evidence],
      paper: existing.paper
        ? { ...existing.paper, sections: [...existing.paper.sections] }
        : null,
    }
  }

  // Apply event payload by type (best-effort, extensible)
  // For v0.1, handle known event types; unknown types are no-ops but still advance store
  const payload = event.payload as Record<string, unknown> | undefined
  const type = event.type

  if (type === 'activity' || type === 'current_activity' || type === 'ACTIVITY_SNAPSHOT' || type === 'ACTIVITY_DELTA') {
    if (payload && typeof payload.current_activity === 'string') {
      nextView.current_activity = payload.current_activity as string
    } else if (payload && typeof payload.activity === 'string') {
      nextView.current_activity = payload.activity as string
    }
  }

  if (type === 'budget_warning' || type === 'budget') {
    if (payload && typeof payload.warning === 'string') {
      nextView.budget_warning = payload.warning as string
    } else if (payload && typeof payload.budget_warning === 'string') {
      nextView.budget_warning = payload.budget_warning as string
    }
  }

  if (type === 'upsert_project' || type === 'project_update') {
    if (payload) {
      if (typeof payload.research_question === 'string') nextView.research_question = payload.research_question
      if (typeof payload.current_activity === 'string') nextView.current_activity = payload.current_activity
      if (typeof payload.budget_warning === 'string') nextView.budget_warning = payload.budget_warning
      if (payload.overview && typeof payload.overview === 'object') {
        nextView.overview = { ...(nextView.overview ?? {}), ...(payload.overview as object) } as ResearchProjectView['overview']
      }
    }
  }

  // Generic merges for literature/hypothesis/experiment/evidence/paper upserts if payload carries them
  if (payload) {
    if (Array.isArray(payload.literature)) {
      nextView.literature = payload.literature as ResearchProjectView['literature']
    }
    if (Array.isArray(payload.hypotheses)) {
      nextView.hypotheses = payload.hypotheses as ResearchProjectView['hypotheses']
    }
    if (Array.isArray(payload.experiments)) {
      nextView.experiments = payload.experiments as ResearchProjectView['experiments']
    }
    if (Array.isArray(payload.evidence)) {
      nextView.evidence = payload.evidence as ResearchProjectView['evidence']
    }
    if (payload.paper && typeof payload.paper === 'object') {
      const paperPayload = payload.paper as { title?: string; sections?: unknown }
      nextView.paper = {
        title: typeof paperPayload.title === 'string' ? paperPayload.title : nextView.paper?.title ?? '',
        sections: Array.isArray(paperPayload.sections)
          ? (paperPayload.sections as ResearchProjectView['paper'] extends { sections: infer S } ? S : never)
          : nextView.paper?.sections ?? [],
      }
    }
  }

  // Handle per-item upsert events
  if (type === 'hypothesis' || type === 'hypothesis_upsert') {
    if (payload && typeof payload.id === 'string') {
      const idx = nextView.hypotheses.findIndex(h => h.id === payload.id)
      const entry = payload as unknown as ResearchProjectView['hypotheses'][number]
      if (idx >= 0) nextView.hypotheses[idx] = { ...nextView.hypotheses[idx], ...entry }
      else nextView.hypotheses.push(entry as ResearchProjectView['hypotheses'][number])
    }
  }

  if (type === 'experiment' || type === 'experiment_upsert') {
    if (payload && typeof payload.id === 'string') {
      const idx = nextView.experiments.findIndex(e => e.id === payload.id)
      const entry = payload as unknown as ResearchProjectView['experiments'][number]
      if (idx >= 0) nextView.experiments[idx] = { ...nextView.experiments[idx], ...entry }
      else nextView.experiments.push(entry as ResearchProjectView['experiments'][number])
    }
  }

  // Persist updated map
  $researchProject.set({ ...current, [event.project_id]: nextView })

  // Also update active atom if it matches this project
  const active = $activeResearchProject.get()
  if (active && active.project_id === event.project_id) {
    $activeResearchProject.set(nextView)
  }
}

/**
 * Direct setter for tests / hydration from Research DB projection.
 */
export function setResearchProjectView(view: ResearchProjectView): void {
  const current = $researchProject.get()
  $researchProject.set({ ...current, [view.project_id]: view })
  // If no active, or active matches, update active as well
  const active = $activeResearchProject.get()
  if (!active || active.project_id === view.project_id) {
    $activeResearchProject.set(view)
  }
}

export function clearResearchProject(projectId: string): void {
  const current = $researchProject.get()
  if (!(projectId in current)) return
  const next = { ...current }
  delete next[projectId]
  $researchProject.set(next)
  const active = $activeResearchProject.get()
  if (active && active.project_id === projectId) {
    $activeResearchProject.set(null)
  }
}
