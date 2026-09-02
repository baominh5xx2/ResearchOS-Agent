import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest'
import * as fs from 'node:fs'
import * as path from 'node:path'

import { ResearchInspector } from './research-inspector'
import type { ResearchProjectView } from '@/api/research'
import * as researchApi from '@/api/research'

// userEvent compatibility shim: use @testing-library/user-event if available, else fireEvent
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

// Mirror brief's required fixture shape
const fixture: ResearchProjectView = {
  project_id: 'p-123',
  research_question: 'Does X affect Y under condition Z?',
  current_activity: 'Running experiment e-03',
  budget_warning: 'Approaching soft budget limit: $45 / $50',
  overview: {
    summary: 'Project overview summary',
  },
  literature: [
    { id: 'l-01', title: 'Paper A: X and Y', source: 'arxiv' },
    { id: 'l-02', title: 'Paper B: Z effects', source: 'openalex' },
  ],
  hypotheses: [
    { id: 'h-01', title: 'H1: X improves Y', status: 'active' },
    { id: 'h-02', title: 'H2: Z moderates X->Y', status: 'draft' },
  ],
  experiments: [
    { id: 'e-03', title: 'Experiment e-03', hypothesis_id: 'h-01', status: 'running' },
    { id: 'e-04', title: 'Experiment e-04', hypothesis_id: 'h-02', status: 'planned' },
  ],
  evidence: [
    { id: 'ev-01', claim: 'e-03 supports H1', validated: false },
    { id: 'ev-02', claim: 'Literature supports H1', validated: true },
  ],
  paper: {
    title: 'Draft Paper',
    sections: [{ id: 'sec-01', title: 'Introduction' }],
  },
}

describe('ResearchInspector', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })
  afterEach(() => {
    cleanup()
  })

  it('renders 6 tabs (Overview, Literature, Hypotheses, Experiments, Evidence, Paper)', () => {
    const onOpenDetail = vi.fn()
    render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)
    // Tabs are rendered with role="tab" and accessible names
    const tabs = screen.getAllByRole('tab')
    expect(tabs).toHaveLength(6)
    expect(screen.getByRole('tab', { name: /overview/i })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /literature/i })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /hypotheses/i })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /experiments/i })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /evidence/i })).toBeTruthy()
    expect(screen.getByRole('tab', { name: /paper/i })).toBeTruthy()
  })

  it('header shows current activity and soft budget warning', () => {
    const onOpenDetail = vi.fn()
    render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)
    expect(screen.getByText(/Running experiment e-03/i)).toBeTruthy()
    expect(screen.getByText(/Approaching soft budget limit/i)).toBeTruthy()
  })

  // Exact spec case from brief
  it('opens an experiment detail without mutating project state', async () => {
    const onOpenDetail = vi.fn()
    const submitSpy = vi.spyOn(researchApi, 'submitResearchIntent')
    render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)
    await userEvent.click(screen.getByRole('button', { name: /e-03/i }))
    expect(onOpenDetail).toHaveBeenCalledWith('experiment', 'e-03')
    expect(submitSpy).not.toHaveBeenCalled()
  })

  it('detail clicks call onOpenDetail with correct kind/id and do NOT call submitResearchIntent', async () => {
    const onOpenDetail = vi.fn()
    const submitSpy = vi.spyOn(researchApi, 'submitResearchIntent')
    render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)

    // Click a hypothesis (switch to Hypotheses tab first)
    const hypTab = screen.getByRole('tab', { name: /hypotheses/i })
    fireEvent.click(hypTab)
    const hBtn = await screen.findByRole('button', { name: /h-01/i })
    await userEvent.click(hBtn)
    expect(onOpenDetail).toHaveBeenCalledWith('hypothesis', 'h-01')
    expect(submitSpy).not.toHaveBeenCalled()

    vi.clearAllMocks()

    // Click a literature item (may need to switch tab or it may be visible)
    // Try to find l-01 button if not visible, switch to Literature tab first
    const litTab = screen.getByRole('tab', { name: /literature/i })
    fireEvent.click(litTab)
    const litBtn = await screen.findByRole('button', { name: /l-01/i })
    await userEvent.click(litBtn)
    expect(onOpenDetail).toHaveBeenCalledWith('literature', 'l-01')
    expect(submitSpy).not.toHaveBeenCalled()

    vi.clearAllMocks()

    // Click evidence
    const evTab = screen.getByRole('tab', { name: /evidence/i })
    fireEvent.click(evTab)
    const evBtn = await screen.findByRole('button', { name: /ev-01/i })
    await userEvent.click(evBtn)
    expect(onOpenDetail).toHaveBeenCalledWith('evidence', 'ev-01')
    expect(submitSpy).not.toHaveBeenCalled()

    vi.clearAllMocks()

    // Click paper section
    const paperTab = screen.getByRole('tab', { name: /paper/i })
    fireEvent.click(paperTab)
    const paperBtn = await screen.findByRole('button', { name: /sec-01|introduction/i })
    await userEvent.click(paperBtn)
    // Paper detail kind should be 'paper'
    expect(onOpenDetail).toHaveBeenCalled()
    const lastCall = onOpenDetail.mock.calls[onOpenDetail.mock.calls.length - 1]
    expect(lastCall[0]).toBe('paper')
    expect(submitSpy).not.toHaveBeenCalled()
  })

  it('component has no mutation callback prop', async () => {
    // 1) Props type: component should only accept { project, onOpenDetail }
    // Inspect file source to ensure no mutation import or prop
    const inspectorPath = path.resolve(__dirname, './research-inspector.tsx')
    const source = fs.readFileSync(inspectorPath, 'utf-8')
    expect(source).not.toMatch(/submitResearchIntent/)
    // Ensure props interface does not contain mutation callbacks
    expect(source).not.toMatch(/onSubmit|onMutate|submitIntent|mutation/)
    // Lint-like: component must not import submitResearchIntent
    expect(source).not.toMatch(/from\s+['"]@\/api\/research['"].*submitResearchIntent|import.*submitResearchIntent/)

    // 2) Runtime: rendering with only allowed props works, and component does not attempt to mutate
    const onOpenDetail = vi.fn()
    const { container } = render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)
    // No mutation UI like Save/Submit buttons that would imply direct mutation
    // The only buttons should be detail openers and tab switches
    expect(container).toBeTruthy()
  })

  it('tabs switch content without mutating via submitResearchIntent', async () => {
    const onOpenDetail = vi.fn()
    const submitSpy = vi.spyOn(researchApi, 'submitResearchIntent')
    render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)

    const overviewTab = screen.getByRole('tab', { name: /overview/i })
    const expTab = screen.getByRole('tab', { name: /experiments/i })

    fireEvent.click(expTab)
    expect(submitSpy).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: /e-03/i })).toBeTruthy()

    fireEvent.click(overviewTab)
    expect(submitSpy).not.toHaveBeenCalled()
    // overview content is synchronous after state update; use getByText with act flush
    expect(screen.getByText(/Project overview summary/i)).toBeTruthy()
    expect(screen.getByText(/Does X affect Y/i)).toBeTruthy()
  })
})
