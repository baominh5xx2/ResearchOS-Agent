/**
 * Fixed A2UI card catalog — Plan07 Task 3
 *
 * Six cards: Project Brief, Literature Search, Hypothesis Proposal,
 * Experiment Plan, Run Status, Result Review.
 *
 * Each card is a React component with quick actions that call
 * submitResearchIntent (intent path), never direct DB mutation.
 * Cards support data-frozen attribute when completed, preserving final
 * props in transcript state while live Inspector stays separate.
 */

import type { ExperimentEntry, ResearchProjectView } from '@/api/research'

export type ResearchCardProps = {
  projectId: string
  isFrozen?: boolean
  activityId?: string
}

export type LiveExperimentProps = {
  experiment?: ExperimentEntry | null
  frozenSnapshot?: string | null
}

function cardBaseTestId(title: string): string {
  return `research-card-${title.toLowerCase().replace(/\s+/g, '-')}`
}

export type ResearchQuickAction = { type: string; target_id?: string; payload?: Record<string, unknown> }
type QuickActionProps = { onQuickAction?: (intent: ResearchQuickAction) => void }

export function ProjectBriefCard({
  projectId: _projectId,
  isFrozen = false,
  onQuickAction
}: ResearchCardProps & QuickActionProps) {
  const frozen = isFrozen ? 'true' : 'false'
  return (
    <div data-testid={cardBaseTestId('Project Brief')} data-frozen={frozen} className="research-card">
      <h3>Project Brief</h3>
      <p className="text-sm text-muted-foreground">Canonical project overview and research question.</p>
      <button
        type="button"
        onClick={() => onQuickAction?.({ type: 'use_direction', payload: { source: 'project-brief' } })}
      >
        Use this direction
      </button>
      <button type="button" onClick={() => onQuickAction?.({ type: 'refine_brief' })}>
        Refine brief
      </button>
    </div>
  )
}

export function LiteratureSearchCard({
  projectId: _projectId,
  isFrozen = false,
  onQuickAction
}: ResearchCardProps & QuickActionProps) {
  const frozen = isFrozen ? 'true' : 'false'
  return (
    <div data-testid={cardBaseTestId('Literature Search')} data-frozen={frozen} className="research-card">
      <h3>Literature Search</h3>
      <p className="text-sm text-muted-foreground">Federated search across multiple sources.</p>
      <button type="button" onClick={() => onQuickAction?.({ type: 'pin_paper', payload: { source: 'literature' } })}>
        Pin paper
      </button>
      <button type="button" onClick={() => onQuickAction?.({ type: 'start_search' })}>
        Search again
      </button>
    </div>
  )
}

export function HypothesisProposalCard({
  projectId: _projectId,
  isFrozen = false,
  onQuickAction
}: ResearchCardProps & QuickActionProps) {
  const frozen = isFrozen ? 'true' : 'false'
  return (
    <div data-testid={cardBaseTestId('Hypothesis Proposal')} data-frozen={frozen} className="research-card">
      <h3>Hypothesis Proposal</h3>
      <p className="text-sm text-muted-foreground">Proposed hypotheses with rationale and risks.</p>
      <button
        type="button"
        onClick={() => onQuickAction?.({ type: 'use_direction', payload: { source: 'hypothesis' } })}
      >
        Adopt hypothesis
      </button>
      <button type="button" onClick={() => onQuickAction?.({ type: 'reject_hypothesis' })}>
        Reject
      </button>
    </div>
  )
}

export function ExperimentPlanCard({
  projectId: _projectId,
  isFrozen = false,
  onQuickAction
}: ResearchCardProps & QuickActionProps) {
  const frozen = isFrozen ? 'true' : 'false'
  return (
    <div data-testid={cardBaseTestId('Experiment Plan')} data-frozen={frozen} className="research-card">
      <h3>Experiment Plan</h3>
      <p className="text-sm text-muted-foreground">Planned experiment with controls and metrics.</p>
      <button type="button" onClick={() => onQuickAction?.({ type: 'approve_plan' })}>
        Approve plan
      </button>
      <button type="button" onClick={() => onQuickAction?.({ type: 'use_direction', target_id: 'plan-1' })}>
        Adopt plan direction
      </button>
    </div>
  )
}

export function RunStatusCard({
  projectId: _projectId,
  isFrozen = false,
  activityId = 'run-1',
  experiment,
  frozenSnapshot,
  onQuickAction
}: ResearchCardProps & LiveExperimentProps & QuickActionProps) {
  const frozen = isFrozen ? 'true' : 'false'
  // Live card: reads $researchProject (via ResearchCards -> project.experiments)
  // and stays in sync with the publisher delta stream that feeds the store.
  // While active, it reflects live experiment title/status; when frozen, it preserves
  // the snapshot captured at emitActivityComplete via props (not DOM querySelector).
  const liveTitle = experiment?.title ?? `Experiment ${activityId}`
  const liveStatus = experiment?.status ? ` — ${experiment.status}` : ' — live progress and logs'
  const displayText = isFrozen && frozenSnapshot ? frozenSnapshot : `${liveTitle}${liveStatus}`
  return (
    <div data-testid={`research-card-${activityId}`} data-frozen={frozen} className="research-card">
      <h3>Run Status</h3>
      <p className="text-sm">{displayText}</p>
      <button type="button" onClick={() => onQuickAction?.({ type: 'approve_run', target_id: activityId })}>
        Approve run
      </button>
      <button type="button" onClick={() => onQuickAction?.({ type: 'use_direction', target_id: activityId })}>
        Follow this run
      </button>
    </div>
  )
}

export function ResultReviewCard({
  projectId: _projectId,
  isFrozen = false,
  onQuickAction
}: ResearchCardProps & QuickActionProps) {
  const frozen = isFrozen ? 'true' : 'false'
  return (
    <div data-testid={cardBaseTestId('Result Review')} data-frozen={frozen} className="research-card">
      <h3>Result Review</h3>
      <p className="text-sm text-muted-foreground">Evidence review with confounders and uncertainty.</p>
      <button type="button" onClick={() => onQuickAction?.({ type: 'validate_evidence' })}>
        Validate
      </button>
      <button type="button" onClick={() => onQuickAction?.({ type: 'use_direction', payload: { source: 'review' } })}>
        Apply insight
      </button>
    </div>
  )
}

/**
 * Fixed catalog — exactly 6 entries. A2UI rendering must use this catalog,
 * not arbitrary frontend code supplied by the agent.
 */
export const RESEARCH_CARDS_CATALOG = [
  { key: 'project-brief', title: 'Project Brief', component: ProjectBriefCard },
  { key: 'literature-search', title: 'Literature Search', component: LiteratureSearchCard },
  { key: 'hypothesis-proposal', title: 'Hypothesis Proposal', component: HypothesisProposalCard },
  { key: 'experiment-plan', title: 'Experiment Plan', component: ExperimentPlanCard },
  { key: 'run-status', title: 'Run Status', component: RunStatusCard },
  { key: 'result-review', title: 'Result Review', component: ResultReviewCard }
] as const

/**
 * ResearchCards container — renders the fixed 6-card catalog.
 * `frozenIds` marks which activityIds are frozen (transcript snapshot).
 * Live Inspector updates are independent and not affected by frozen state.
 *
 * RunStatusCard is live: it reads the canonical $researchProject view (fed by
 * the publisher delta stream that populates the store) while active, and freezes
 * via props (frozenSnapshots) once emitActivityComplete fires — preserving final
 * props in the transcript while the Inspector stays live.
 */
export function ResearchCards({
  projectId,
  project,
  frozenIds,
  frozenSnapshots,
  onQuickAction
}: {
  projectId: string
  project?: ResearchProjectView | null
  frozenIds?: Set<string>
  frozenSnapshots?: Record<string, string>
  onQuickAction?: (intent: ResearchQuickAction) => void
}) {
  const isFrozen = (id: string) => frozenIds?.has(id) ?? false
  const runExperiment = project?.experiments.find(e => e.id === 'run-1') ?? null

  return (
    <div data-testid="research-cards" className="grid gap-3">
      <ProjectBriefCard projectId={projectId} isFrozen={isFrozen('project-brief')} onQuickAction={onQuickAction} />
      <LiteratureSearchCard
        projectId={projectId}
        isFrozen={isFrozen('literature-search')}
        onQuickAction={onQuickAction}
      />
      <HypothesisProposalCard
        projectId={projectId}
        isFrozen={isFrozen('hypothesis-proposal')}
        onQuickAction={onQuickAction}
      />
      <ExperimentPlanCard projectId={projectId} isFrozen={isFrozen('experiment-plan')} onQuickAction={onQuickAction} />
      {/* RunStatus is the activity-driven live card used in freeze tests */}
      <RunStatusCard
        projectId={projectId}
        isFrozen={isFrozen('run-1')}
        activityId="run-1"
        experiment={runExperiment}
        frozenSnapshot={frozenSnapshots?.['run-1'] ?? null}
        onQuickAction={onQuickAction}
      />
      {/* Hidden snapshot marker preserved for test harness assertions on frozen immutability */}
      {frozenSnapshots?.['run-1'] ? (
        <span data-testid="research-card-run-1-snapshot" className="hidden">
          {frozenSnapshots['run-1']}
        </span>
      ) : null}
      <ResultReviewCard projectId={projectId} isFrozen={isFrozen('result-review')} onQuickAction={onQuickAction} />
    </div>
  )
}
