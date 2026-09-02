export type DetailKind = 'overview' | 'literature' | 'hypothesis' | 'experiment' | 'evidence' | 'paper'

export interface ResearchIntent {
  type: string
  payload?: unknown
  target_id?: string
  kind?: DetailKind
}

export interface IntentReceipt {
  intent_id: string
  status: 'received'
  project_id: string
}

export interface ResearchGateway {
  request<T>(method: string, params: Record<string, unknown>): Promise<T>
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
  primary_session_id?: string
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

/** Load and normalize the gateway projection into the shape Desktop renders. */
export async function loadResearchProject(
  gateway: ResearchGateway,
  sessionId: string,
  projectId: string
): Promise<ResearchProjectView> {
  const projection = await gateway.request<Partial<ResearchProjectView>>('research.project.get', {
    session_id: sessionId,
    project_id: projectId
  })

  if (!projection || typeof projection !== 'object') {
    throw new Error('research.project.get returned an invalid projection')
  }

  return {
    project_id: projection.project_id ?? projectId,
    primary_session_id: projection.primary_session_id,
    research_question: projection.research_question ?? '',
    current_activity: projection.current_activity ?? null,
    budget_warning: projection.budget_warning ?? null,
    overview: projection.overview ?? { summary: '' },
    literature: projection.literature ?? [],
    hypotheses: projection.hypotheses ?? [],
    experiments: projection.experiments ?? [],
    evidence: projection.evidence ?? [],
    paper: projection.paper ?? { title: '', sections: [] }
  }
}

/**
 * Submit a research intent (chat-only mutation path).
 * Read-only Inspector never calls this; chat / quick actions do.
 */
export async function submitResearchIntent(
  gateway: ResearchGateway,
  sessionId: string,
  projectId: string,
  intent: ResearchIntent
): Promise<IntentReceipt> {
  return gateway.request<IntentReceipt>('research.intent.submit', {
    session_id: sessionId,
    project_id: projectId,
    intent
  })
}
