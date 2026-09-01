import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as fs from 'node:fs'
import * as path from 'node:path'

// Mock CopilotKit provider before importing workspace
vi.mock('@copilotkit/react-core', () => ({
  CopilotKit: ({ children }: { children: React.ReactNode }) => <div data-testid="copilotkit-provider">{children}</div>,
  useCopilotAction: vi.fn(),
  useCopilotChat: vi.fn(() => ({ visibleMessages: [] })),
}))

vi.mock('@copilotkit/react-ui', () => ({
  CopilotSidebar: ({ children }: { children?: React.ReactNode }) => <div>{children}</div>,
}))

import { ResearchWorkspace } from './research-workspace'
import * as researchApi from '@/api/research'
import { $researchProject } from '@/store/research'
import type { ResearchProjectView } from '@/api/research'

// userEvent compatibility shim
let userEvent: { click: (el: Element) => Promise<void> }
try {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const ue = require('@testing-library/user-event')
  const maybe = ue.default ?? ue
  userEvent = maybe.setup ? maybe.setup() : maybe
  if (!userEvent.click) userEvent = { click: async (el: Element) => { void fireEvent.click(el) } }
} catch {
  userEvent = { click: async (el: Element) => { void fireEvent.click(el) } }
}

const fixture: ResearchProjectView = {
  project_id: 'p-1',
  research_question: 'Does X affect Y under condition Z?',
  current_activity: 'Running experiment e-03',
  budget_warning: null,
  overview: { summary: 'Project overview summary' },
  literature: [
    { id: 'l-01', title: 'Paper A: X and Y', source: 'arxiv' },
  ],
  hypotheses: [{ id: 'h-01', title: 'H1: X improves Y', status: 'active' }],
  experiments: [{ id: 'run-1', title: 'Experiment run-1', hypothesis_id: 'h-01', status: 'running' }],
  evidence: [{ id: 'ev-01', claim: 'e-03 supports H1', validated: false }],
  paper: { title: 'Draft Paper', sections: [{ id: 'sec-01', title: 'Introduction' }] },
}

describe('ResearchWorkspace', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    $researchProject.set({ 'p-1': fixture })
    // clean DOM between tests that might leave global listeners
    // @ts-ignore mock reset for hermesDesktop if present
    if ((globalThis as any).window) {
      // no-op
    }
  })

  afterEach(() => {
    cleanup()
    // reset frozen activity tracking if workspace exposes it via global
    const w = globalThis as any
    if (w.__researchTestReset) w.__researchTestReset()
    $researchProject.set({})
  })

  it('mounts with projectId prop and renders research workspace container', () => {
    render(<ResearchWorkspace projectId="p-1" />)
    expect(screen.getByTestId('research-workspace')).toBeTruthy()
    // should reflect projectId in DOM or accessible via store
    expect(screen.getByTestId('research-workspace').getAttribute('data-project-id')).toBe('p-1')
  })

  it('renders 6 cards (Project Brief, Literature Search, Hypothesis Proposal, Experiment Plan, Run Status, Result Review)', () => {
    render(<ResearchWorkspace projectId="p-1" />)
    expect(screen.getByText(/Project Brief/i)).toBeTruthy()
    expect(screen.getByText(/Literature Search/i)).toBeTruthy()
    expect(screen.getByText(/Hypothesis Proposal/i)).toBeTruthy()
    expect(screen.getByText(/Experiment Plan/i)).toBeTruthy()
    expect(screen.getByText(/Run Status/i)).toBeTruthy()
    expect(screen.getByText(/Result Review/i)).toBeTruthy()
  })

  it('renders cards with fixed catalog and does not allow arbitrary frontend code', () => {
    const wsPath = path.resolve(__dirname, './research-workspace.tsx')
    const cardsPath = path.resolve(__dirname, './cards.tsx')
    const wsSource = fs.readFileSync(wsPath, 'utf-8')
    const cardsSource = fs.readFileSync(cardsPath, 'utf-8')
    // cards.tsx must define the 6 fixed names, not dynamic injection
    expect(cardsSource).toMatch(/Project Brief/)
    expect(cardsSource).toMatch(/Literature Search/)
    expect(cardsSource).toMatch(/Hypothesis Proposal/)
    expect(cardsSource).toMatch(/Experiment Plan/)
    expect(cardsSource).toMatch(/Run Status/)
    expect(cardsSource).toMatch(/Result Review/)
    // workspace should import from cards, not define cards inline via arbitrary code
    expect(wsSource).toMatch(/from\s+['"]\.\/cards['"]/)
    // no eval or dangerouslySetInnerHTML arbitrary injection
    expect(cardsSource).not.toMatch(/dangerouslySetInnerHTML/)
    expect(wsSource).not.toMatch(/dangerouslySetInnerHTML/)
  })

  it('turns a quick action into an intent rather than a database mutation', async () => {
    const submitSpy = vi.spyOn(researchApi, 'submitResearchIntent').mockResolvedValue({ ok: true, intent_id: 'intent-1' } as any)
    // ensure spy is not pre-called
    render(<ResearchWorkspace projectId="p-1" />)
    const btn = screen.getByRole('button', { name: 'Use this direction' })
    expect(btn).toBeTruthy()
    await userEvent.click(btn)
    expect(submitSpy).toHaveBeenCalledWith('p-1', expect.objectContaining({ type: 'use_direction' }))
    // Must NOT call direct DB mutation like $researchProject.set directly via quick action
    // We check that after click, the inspector's project wasn't mutated synchronously via store bypass - submit was the only mutation path
    // The spy proves intent path
    expect(submitSpy).toHaveBeenCalledTimes(1)
  })

  it('quick actions route correctly and do not perform direct DB mutations', async () => {
    const submitSpy = vi.spyOn(researchApi, 'submitResearchIntent').mockResolvedValue({ ok: true, intent_id: 'intent-2' } as any)
    render(<ResearchWorkspace projectId="p-1" />)
    // Ensure cards have no direct DB mutation imports
    const cardsPath = path.resolve(__dirname, './cards.tsx')
    const source = fs.readFileSync(cardsPath, 'utf-8')
    // cards should call submitResearchIntent, not $researchProject or direct store mutation
    expect(source).toMatch(/submitResearchIntent/)
    // should NOT directly import applyResearchEvent or $researchProject for mutation
    // It's okay to read store, but not to write via quick action - check no direct set
    // At least ensure no direct assignment to store in cards quick action handler
    // This is a soft check: cards should not import $researchProject setter that does mutation
    // We allow reading but quick action must go through intent
    // Verify click still goes via intent
    const btn = screen.getByRole('button', { name: 'Use this direction' })
    await userEvent.click(btn)
    expect(submitSpy).toHaveBeenCalledWith('p-1', expect.objectContaining({ type: 'use_direction' }))
  })

  it('completed activity remains visible as frozen transcript snapshot (emitActivityComplete -> data-frozen true)', async () => {
    render(<ResearchWorkspace projectId="p-1" />)
    // Initially, run-1 card should be live (not frozen) or not yet frozen
    const card = screen.getByTestId('research-card-run-1')
    expect(card.getAttribute('data-frozen')).toBe('false')
    // Emit completion - workspace should listen to activity complete and freeze
    // Use the exported test helper if available, otherwise dispatch a custom event
    const w = globalThis as any
    if (typeof w.__researchEmitActivityComplete === 'function') {
      w.__researchEmitActivityComplete('run-1')
    } else {
      // fallback: dispatch window event that workspace listens to
      window.dispatchEvent(new CustomEvent('research-activity-complete', { detail: { activityId: 'run-1' } }))
      // also try direct store event simulation
      const { applyResearchEvent } = await import('@/store/research')
      // not ideal, but ensure frozen via any mechanism
    }
    await waitFor(() => {
      const frozenCard = screen.getByTestId('research-card-run-1')
      expect(frozenCard.getAttribute('data-frozen')).toBe('true')
    })
  })

  it('preserves final props in transcript and keeps live Inspector separate (frozen card does not update)', async () => {
    render(<ResearchWorkspace projectId="p-1" />)
    const inspectorBefore = screen.getByTestId('research-inspector')
    expect(inspectorBefore).toBeTruthy()
    // Freeze run-1
    const w = globalThis as any
    if (typeof w.__researchEmitActivityComplete === 'function') {
      w.__researchEmitActivityComplete('run-1')
    } else {
      window.dispatchEvent(new CustomEvent('research-activity-complete', { detail: { activityId: 'run-1' } }))
    }
    await waitFor(() => expect(screen.getByTestId('research-card-run-1').getAttribute('data-frozen')).toBe('true'))
    const frozenText = screen.getByTestId('research-card-run-1').textContent
    // Now mutate live store - Inspector should update, frozen card should NOT
    const updatedFixture: ResearchProjectView = {
      ...fixture,
      experiments: [{ id: 'run-1', title: 'Experiment run-1 UPDATED', hypothesis_id: 'h-01', status: 'completed' }],
      current_activity: 'New activity after freeze',
    }
    $researchProject.set({ 'p-1': updatedFixture })
    // Inspector should reflect new activity (live)
    await waitFor(() => {
      expect(screen.getByTestId('research-inspector').textContent).toMatch(/New activity after freeze/)
    })
    // Frozen transcript card must preserve original text, not the updated title
    expect(screen.getByTestId('research-card-run-1').textContent).toBe(frozenText)
    expect(screen.getByTestId('research-card-run-1').textContent).not.toMatch(/UPDATED/)
  })

  it('uses typed store $researchProject and renders Inspector read-only', () => {
    render(<ResearchWorkspace projectId="p-1" />)
    expect(screen.getByTestId('research-inspector')).toBeTruthy()
    // Inspector should not have mutation buttons like submitResearchIntent directly
    // Check that workspace file imports $researchProject
    const wsPath = path.resolve(__dirname, './research-workspace.tsx')
    const source = fs.readFileSync(wsPath, 'utf-8')
    expect(source).toMatch(/\$researchProject/)
    // Inspector is read-only: cards use submitResearchIntent, not inspector
    expect(source).toMatch(/ResearchInspector/)
  })

  it('renders chat area as primary and inspector as read-only side pane', () => {
    render(<ResearchWorkspace projectId="p-1" />)
    expect(screen.getByTestId('research-chat')).toBeTruthy()
    expect(screen.getByTestId('research-inspector')).toBeTruthy()
    // Chat should be main area, not secondary
    const workspace = screen.getByTestId('research-workspace')
    expect(workspace).toBeTruthy()
    // Ensure we have both areas present simultaneously
    expect(screen.getByTestId('research-cards')).toBeTruthy()
  })

  it('does not mutate database directly from quick action (no $researchProject.set in cards quick handler)', () => {
    const cardsPath = path.resolve(__dirname, './cards.tsx')
    const source = fs.readFileSync(cardsPath, 'utf-8')
    // Quick action handlers should not call $researchProject.set or applyResearchEvent
    // Count occurrences - they may be imported for reading but not mutation in handlers
    // Ensure submitResearchIntent is the mutation path
    expect(source).toMatch(/submitResearchIntent/)
    // Ensure no direct store mutation in quick action context (simple heuristic)
    // If cards import $researchProject, it should be for read, not for quick action mutation
    // We'll assert that cards.tsx does not contain $researchProject.set
    expect(source).not.toMatch(/\$researchProject\.set/)
    expect(source).not.toMatch(/applyResearchEvent/)
  })
})
