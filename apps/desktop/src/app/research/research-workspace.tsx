/**
 * ResearchWorkspace — Plan07 Task 3
 *
 * Mounted at /research/:projectId as a lazy full-page route (see surfaces.tsx).
 * Uses typed store $researchProject, renders chat area + Inspector + cards,
 * wraps with CopilotKit provider using runtime URL from the loopback
 * research-copilot-runtime (proxies authenticated Hermes AG-UI endpoint).
 *
 * Activity cards update while active then freeze: emitActivityComplete freezes
 * the transcript snapshot (data-frozen="true") and preserves final props,
 * while the live Inspector (ResearchInspector) continues to reflect
 * $researchProject updates independently.
 */

import { useStore } from '@nanostores/react'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { CopilotKit } from '@copilotkit/react-core'

import { ResearchInspector } from './research-inspector'
import { ResearchCards } from './cards'
import { loadResearchProject } from '@/api/research'
import type { ResearchEvent, ResearchProjectView } from '@/api/research'
import { $gateway } from '@/store/gateway'
import { $researchProject, applyResearchEvent, setResearchProjectView } from '@/store/research'
import { $activeSessionId } from '@/store/session'
import type { HermesGateway } from '@/hermes'
import type { ResearchQuickAction } from './cards'

export interface ResearchWorkspaceProps {
  projectId: string
  chat?: ReactNode
  gateway?: HermesGateway | null
}

/**
 * Workspace component with projectId prop (typed store, chat primary,
 * Inspector read-only). Rendered at /research/:projectId.
 */
export function ResearchWorkspace({ projectId, chat, gateway: gatewayProp }: ResearchWorkspaceProps) {
  const projects = useStore($researchProject)
  const sessionId = useStore($activeSessionId)
  // Subscribe rather than snapshotting activeGateway(): an initially closed
  // gateway must hydrate the Inspector as soon as it becomes available.
  const storeGateway = useStore($gateway)
  const gateway = gatewayProp ?? storeGateway
  const project: ResearchProjectView = useMemo(() => {
    const p = projects[projectId]
    if (p) return p
    // Fallback when store not yet hydrated — keep workspace mountable
    return {
      project_id: projectId,
      research_question: '',
      current_activity: null,
      budget_warning: null,
      overview: { summary: '' },
      literature: [],
      hypotheses: [],
      experiments: [],
      evidence: [],
      paper: { title: '', sections: [] }
    }
  }, [projects, projectId])

  useEffect(() => {
    if (!gateway || !sessionId) return
    let cancelled = false

    void loadResearchProject(gateway, sessionId, projectId)
      .then(view => {
        if (!cancelled) setResearchProjectView(view)
      })
      .catch(() => undefined)

    return () => {
      cancelled = true
    }
  }, [gateway, projectId, sessionId])

  const handleQuickAction = useCallback(
    (intent: ResearchQuickAction) => {
      const targetSessionId = project?.primary_session_id ?? sessionId
      if (!gateway || !targetSessionId) return
      // This is intentionally a normal Hermes turn. The agent summarizes and
      // asks for confirmation before canonical Research state is committed.
      void gateway
        .request('prompt.submit', {
          session_id: targetSessionId,
          text: `[Research quick action for project ${projectId}] ${JSON.stringify(intent)}`
        })
        .catch(() => undefined)
    },
    [gateway, project?.primary_session_id, projectId, sessionId]
  )

  // Frozen transcript state — separate from live Inspector.
  // Cards that have completed preserve final props; Inspector stays live.
  const [frozenIds, setFrozenIds] = useState<Set<string>>(() => new Set())
  const [frozenSnapshots, setFrozenSnapshots] = useState<Record<string, string>>({})

  const emitActivityComplete = useCallback(
    (activityId: string) => {
      if (!activityId) return
      // Freeze via live props from typed store $researchProject (or catch-up via
      // ResearchAguiPublisher delta → applyResearchEvent → $researchProject), not
      // via DOM querySelector. Capture the live experiment / activity props at
      // completion time and preserve them in frozenSnapshots; subsequent live
      // $researchProject updates (Inspector) do not mutate the frozen transcript.
      const current = $researchProject.get()[projectId]
      const liveExp = current?.experiments.find(e => e.id === activityId)
      // Snapshot preserves final display text for the frozen card — live title/status before freeze.
      // Fallback to DOM only if store not yet hydrated (e.g., initial mount fallback fixture).
      const snapshot = liveExp
        ? `${liveExp.title} — ${liveExp.status ?? ''}`.trim()
        : (document.querySelector(`[data-testid="research-card-${activityId}"]`)?.textContent ?? '')
      setFrozenSnapshots(prev => ({ ...prev, [activityId]: snapshot }))
      setFrozenIds(prev => {
        const next = new Set(prev)
        next.add(activityId)
        return next
      })
    },
    [projectId]
  )

  useEffect(() => {
    if (!gateway) return

    return gateway.onEvent(event => {
      const raw = event as unknown as { params?: ResearchEvent }
      const researchEvent = raw.params
      if (!researchEvent || researchEvent.project_id !== projectId) return
      applyResearchEvent(researchEvent)
      if (researchEvent.type === 'ACTIVITY_COMPLETE' && researchEvent.activity_id) {
        emitActivityComplete(researchEvent.activity_id)
      }
    })
  }, [emitActivityComplete, gateway, projectId])

  // Expose test helpers globally for unit + e2e (loopback-only, not user-visible service)
  useEffect(() => {
    const w = window as unknown as Record<string, unknown>
    w.__researchEmitActivityComplete = emitActivityComplete
    w.__researchTestReset = () => {
      setFrozenIds(new Set())
      setFrozenSnapshots({})
    }
    // Also expose namespaced for e2e spec's app.research shape
    const existing = (w as unknown as { app?: unknown }).app
    if (!existing) {
      ;(w as unknown as { app: unknown }).app = {
        research: { emitActivityComplete }
      }
    } else if (typeof existing === 'object' && existing !== null && !('research' in (existing as object))) {
      ;(existing as Record<string, unknown>).research = { emitActivityComplete }
    }

    const handler = (e: Event) => {
      const detail = (e as CustomEvent<{ activityId: string }>).detail
      if (detail?.activityId) emitActivityComplete(detail.activityId)
    }
    window.addEventListener('research-activity-complete', handler as EventListener)
    // Also listen to gateway-style AG-UI complete events if forwarded via store
    const gatewayHandler = (e: Event) => {
      const d = (e as CustomEvent<{ activity_id?: string; activityId?: string }>).detail
      const id = d?.activity_id ?? d?.activityId
      if (id) emitActivityComplete(id)
    }
    window.addEventListener('research-agui-complete', gatewayHandler as EventListener)

    return () => {
      window.removeEventListener('research-activity-complete', handler as EventListener)
      window.removeEventListener('research-agui-complete', gatewayHandler as EventListener)
      delete w.__researchEmitActivityComplete
      delete w.__researchTestReset
      // Do not delete w.app entirely — other harnesses may use it
    }
  }, [emitActivityComplete])

  // CopilotKit runtime URL — loopback proxy URL from research-copilot-runtime.
  // In renderer we read it via IPC when available, otherwise use loopback placeholder.
  const [runtimeUrl, setRuntimeUrl] = useState<string>('http://127.0.0.1:0')
  useEffect(() => {
    const w = window as unknown as {
      hermesDesktop?: { getResearchCopilotUrl?: () => Promise<string | null> }
    }
    if (w.hermesDesktop?.getResearchCopilotUrl) {
      void w.hermesDesktop
        .getResearchCopilotUrl()
        .then(url => {
          if (url) setRuntimeUrl(url)
        })
        .catch(() => {
          // keep placeholder — runtime not yet started is not fatal
        })
    } else {
      // Fallback: try legacy IPC name used in main.ts
      const anyWindow = window as unknown as { hermesDesktop?: Record<string, unknown> }
      const getUrl = (anyWindow.hermesDesktop as unknown as Record<string, () => Promise<string | null>>)?.[
        'get-research-copilot-url'
      ]
      if (typeof getUrl === 'function') {
        void getUrl()
          .then(url => {
            if (url) setRuntimeUrl(url)
          })
          .catch(() => {})
      }
    }
  }, [])

  const handleOpenDetail = useCallback((_kind: string, _id: string) => {
    // Inspector read-only: detail open is navigation, not mutation.
    // Intentionally no submitResearchIntent here — that is card quick-action path.
  }, [])

  return (
    <CopilotKit runtimeUrl={runtimeUrl}>
      <div
        data-testid="research-workspace"
        data-project-id={projectId}
        className="research-workspace flex h-full min-h-0"
      >
        {/* Primary chat area — remains the main interaction surface */}
        <div data-testid="research-chat" className="flex min-h-0 flex-1 flex-col">
          {chat ?? <div className="flex-1" data-testid="research-chat-unavailable" />}
          <div className="border-t p-4">
            <ResearchCards
              projectId={projectId}
              project={project}
              frozenIds={frozenIds}
              frozenSnapshots={frozenSnapshots}
              onQuickAction={handleQuickAction}
            />
          </div>
        </div>

        {/* Live Inspector — read-only, separate from frozen transcript */}
        <aside className="w-[360px] shrink-0 border-l bg-muted/20" data-testid="research-inspector-container">
          <ResearchInspector project={project} onOpenDetail={handleOpenDetail as never} />
        </aside>
      </div>
    </CopilotKit>
  )
}

/**
 * Wrapper for lazy route mounting that reads projectId from URL params.
 * Not used directly in unit tests (they pass projectId prop), but required
 * for surfaces.tsx lazy route.
 */
export function ResearchWorkspaceRouteWrapper() {
  // This indirection keeps the direct ResearchWorkspace({projectId}) API for
  // tests while allowing the router to mount without prop drilling.
  // The actual wrapper is created inline in surfaces.tsx via useParams;
  // we export this as a placeholder for type-checking.
  return null
}
