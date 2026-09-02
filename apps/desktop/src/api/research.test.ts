import { describe, expect, it, vi } from 'vitest'

import { loadResearchProject, submitResearchIntent } from './research'

describe('Research gateway adapter', () => {
  it('hydrates a desktop project view from the project gateway response', async () => {
    const gateway = {
      request: vi.fn().mockResolvedValue({
        project_id: 'project-7',
        research_question: 'Which model is more reliable?',
        revision: 3
      })
    }

    await expect(loadResearchProject(gateway, 'session-4', 'project-7')).resolves.toEqual({
      project_id: 'project-7',
      research_question: 'Which model is more reliable?',
      current_activity: null,
      budget_warning: null,
      overview: { summary: '' },
      literature: [],
      hypotheses: [],
      experiments: [],
      evidence: [],
      paper: { title: '', sections: [] }
    })
    expect(gateway.request).toHaveBeenCalledWith('research.project.get', {
      session_id: 'session-4',
      project_id: 'project-7'
    })
  })

  it('submits an intent through the gateway without a local mutation path', async () => {
    const gateway = {
      request: vi.fn().mockResolvedValue({
        intent_id: 'intent-9',
        status: 'received',
        project_id: 'project-7'
      })
    }
    const intent = { type: 'hypothesis.propose', payload: { text: 'Use a held-out benchmark.' } }

    await expect(submitResearchIntent(gateway, 'session-4', 'project-7', intent)).resolves.toEqual({
      intent_id: 'intent-9',
      status: 'received',
      project_id: 'project-7'
    })
    expect(gateway.request).toHaveBeenCalledWith('research.intent.submit', {
      session_id: 'session-4',
      project_id: 'project-7',
      intent
    })
  })

  it('reports a malformed project response as a gateway boundary error', async () => {
    const gateway = {
      request: vi.fn().mockResolvedValue(null)
    }

    await expect(loadResearchProject(gateway, 'session-4', 'project-7')).rejects.toThrow(
      'research.project.get returned an invalid projection'
    )
  })
})
