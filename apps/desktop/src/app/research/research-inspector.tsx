import { useState } from 'react'

import type { DetailKind, ResearchProjectView } from '@/api/research'

export interface ResearchInspectorProps {
  project: ResearchProjectView
  onOpenDetail: (kind: DetailKind, id: string) => void
}

type TabId = 'Overview' | 'Literature' | 'Hypotheses' | 'Experiments' | 'Evidence' | 'Paper'

const TABS: TabId[] = ['Overview', 'Literature', 'Hypotheses', 'Experiments', 'Evidence', 'Paper']

function tabToKind(tab: TabId): DetailKind | null {
  switch (tab) {
    case 'Overview':
      return 'overview'
    case 'Literature':
      return 'literature'
    case 'Hypotheses':
      return 'hypothesis'
    case 'Experiments':
      return 'experiment'
    case 'Evidence':
      return 'evidence'
    case 'Paper':
      return 'paper'
    default:
      return null
  }
}

export function ResearchInspector({ project, onOpenDetail }: ResearchInspectorProps) {
  const [activeTab, setActiveTab] = useState<TabId>('Experiments')

  const currentActivity = project.current_activity ?? ''
  const budgetWarning = project.budget_warning ?? ''

  return (
    <div className="research-inspector flex h-full flex-col" data-testid="research-inspector">
      <header className="border-b px-3 py-2" data-testid="research-inspector-header">
        {currentActivity ? <div data-testid="current-activity">{currentActivity}</div> : null}
        {budgetWarning ? <div data-testid="budget-warning">{budgetWarning}</div> : null}
        {!currentActivity && !budgetWarning ? <div className="text-muted-foreground text-xs">No active work</div> : null}
      </header>

      <div role="tablist" aria-label="Research sections" className="flex gap-1 border-b px-2 py-1">
        {TABS.map(tab => (
          <button
            key={tab}
            role="tab"
            aria-selected={activeTab === tab}
            aria-controls={`panel-${tab}`}
            id={`tab-${tab}`}
            onClick={() => setActiveTab(tab)}
            className={
              activeTab === tab
                ? 'bg-muted rounded px-3 py-1 text-sm font-medium'
                : 'rounded px-3 py-1 text-sm'
            }
          >
            {tab}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-auto p-3">
        {activeTab === 'Overview' && (
          <div role="tabpanel" id="panel-Overview" aria-labelledby="tab-Overview">
            <h3 className="mb-2 text-sm font-semibold">Research Question</h3>
            <p className="mb-3 text-sm">{project.research_question}</p>
            {project.overview?.summary ? <p className="text-sm">{project.overview.summary}</p> : null}
            {project.overview?.summary ? null : <p className="text-muted-foreground text-xs">No overview</p>}
            <button
              className="sr-only"
              onClick={() => {
                const k = tabToKind('Overview')
                if (k) onOpenDetail(k, project.project_id)
              }}
            >
              open overview
            </button>
          </div>
        )}

        {activeTab === 'Literature' && (
          <div role="tabpanel" id="panel-Literature" aria-labelledby="tab-Literature">
            {project.literature.length === 0 ? (
              <p className="text-muted-foreground text-xs">No literature</p>
            ) : (
              <ul className="space-y-1">
                {project.literature.map(entry => (
                  <li key={entry.id}>
                    <button
                      onClick={() => onOpenDetail('literature', entry.id)}
                      className="text-left text-sm underline"
                    >
                      {entry.id}: {entry.title}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {activeTab === 'Hypotheses' && (
          <div role="tabpanel" id="panel-Hypotheses" aria-labelledby="tab-Hypotheses">
            {project.hypotheses.length === 0 ? (
              <p className="text-muted-foreground text-xs">No hypotheses</p>
            ) : (
              <ul className="space-y-1">
                {project.hypotheses.map(h => (
                  <li key={h.id}>
                    <button onClick={() => onOpenDetail('hypothesis', h.id)} className="text-left text-sm underline">
                      {h.id}: {h.title}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {activeTab === 'Experiments' && (
          <div role="tabpanel" id="panel-Experiments" aria-labelledby="tab-Experiments">
            {project.experiments.length === 0 ? (
              <p className="text-muted-foreground text-xs">No experiments</p>
            ) : (
              <ul className="space-y-1">
                {project.experiments.map(exp => (
                  <li key={exp.id}>
                    <button onClick={() => onOpenDetail('experiment', exp.id)} className="text-left text-sm underline">
                      {exp.id}: {exp.title}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {activeTab === 'Evidence' && (
          <div role="tabpanel" id="panel-Evidence" aria-labelledby="tab-Evidence">
            {project.evidence.length === 0 ? (
              <p className="text-muted-foreground text-xs">No evidence</p>
            ) : (
              <ul className="space-y-1">
                {project.evidence.map(ev => (
                  <li key={ev.id}>
                    <button onClick={() => onOpenDetail('evidence', ev.id)} className="text-left text-sm underline">
                      {ev.id}: {ev.claim}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {activeTab === 'Paper' && (
          <div role="tabpanel" id="panel-Paper" aria-labelledby="tab-Paper">
            <h4 className="mb-2 text-sm font-semibold">{project.paper?.title ?? 'Paper'}</h4>
            {!project.paper || project.paper.sections.length === 0 ? (
              <p className="text-muted-foreground text-xs">No paper sections</p>
            ) : (
              <ul className="space-y-1">
                {project.paper.sections.map(sec => (
                  <li key={sec.id}>
                    <button onClick={() => onOpenDetail('paper', sec.id)} className="text-left text-sm underline">
                      {sec.id}: {sec.title}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
