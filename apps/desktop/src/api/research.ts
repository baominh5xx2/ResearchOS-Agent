import { hermesApi } from './client'

export type DetailKind = 'overview' | 'literature' | 'hypothesis' | 'experiment' | 'evidence' | 'paper'

export interface ResearchIntent {
  type: string
  payload?: unknown
  target_id?: string
  kind?: DetailKind
}

export interface IntentReceipt {
  ok: boolean
  intent_id: string
  message?: string
}

export interface LiteratureEntry {
  id: string
  title: string
  source?: string
  doi?: string | null
  url?: string | null
}

export interface HypothesisEntry {
  id: string
  title: string
  status?: string
  rationale?: string
}

export interface ExperimentEntry {
  id: string
  title: string
  hypothesis_id?: string | null
  status?: string
  runner?: string | null
}

export interface EvidenceEntry {
  id: string
  claim: string
  validated?: boolean
  source_id?: string | null
}

export interface PaperSection {
  id: string
  title: string
}

export interface ResearchProjectView {
  project_id: string
  research_question: string
  current_activity?: string | null
  budget_warning?: string | null
  overview?: {
    summary?: string
  } | null
  literature: LiteratureEntry[]
  hypotheses: HypothesisEntry[]
  experiments: ExperimentEntry[]
  evidence: EvidenceEntry[]
  paper?: {
    title?: string
    sections: PaperSection[]
  } | null
}

export interface ResearchEvent {
  project_id: string
  type: string
  payload?: unknown
  seq?: number
  timestamp?: number
  activity_id?: string
  kind?: DetailKind
  id?: string
}

/**
 * Fetch a research project view by id.
 * For now, delegates to the backend REST endpoint if available,
 * otherwise resolves with a minimal stub (tests mock this).
 */
export async function getResearchProject(projectId: string): Promise<ResearchProjectView> {
  if (!projectId) throw new Error('projectId required')
  // Prefer backend REST if configured
  try {
    return await hermesApi<ResearchProjectView>({
      path: `/api/research/projects/${encodeURIComponent(projectId)}`,
    })
  } catch (err: unknown) {
    const e = err as { status?: number; statusCode?: number; code?: string; message?: string }
    const msg = String(e?.message ?? (err as unknown) ?? '')
    const isNotFound =
      e?.status === 404 ||
      e?.statusCode === 404 ||
      e?.code === 'NOT_FOUND' ||
      msg.includes('404') ||
      msg.toLowerCase().includes('not found') ||
      msg.includes('NOT_FOUND') ||
      msg.includes('missing on the Hermes backend')
    if (isNotFound) {
      const stub: ResearchProjectView = {
        project_id: projectId,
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
      return stub
    }
    throw err
  }
}

/**
 * Submit a research intent (chat-only mutation path).
 * Read-only Inspector never calls this; chat / quick actions do.
 */
export async function submitResearchIntent(
  projectId: string,
  intent: ResearchIntent
): Promise<IntentReceipt> {
  if (!projectId) throw new Error('projectId required')
  return hermesApi<IntentReceipt>({
    path: `/api/research/projects/${encodeURIComponent(projectId)}/intents`,
    method: 'POST',
    body: { intent },
  })
}
