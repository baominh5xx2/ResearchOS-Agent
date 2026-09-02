import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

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

import { ResearchProviderSettings } from './research-providers'
import type { ProviderReadiness } from './research-providers'

const colabNotInstalled: ProviderReadiness = {
  provider: 'colab',
  state: 'not_installed',
  blocking: false,
  detail: 'not installed, skippable',
  repair_instruction: 'Install Colab CLI via pipx install colab-cli; authenticate via colab auth login. Skippable — local execution remains available.',
}

const localReady: ProviderReadiness = {
  provider: 'local',
  state: 'ready',
  blocking: false,
  detail: 'ready',
  repair_instruction: 'Local execution uses the detected Python environment.',
}

const modalNeedsAuth: ProviderReadiness = {
  provider: 'modal',
  state: 'needs_auth',
  blocking: false,
  detail: 'needs authentication',
  repair_instruction: 'Install Modal via pip install modal and authenticate with modal token new.',
}

const wandbVerificationFailed: ProviderReadiness = {
  provider: 'wandb',
  state: 'verification_failed',
  blocking: false,
  detail: 'verification failed',
  repair_instruction: 'Install W&B via pip install wandb and authenticate with wandb login.',
}

const huggingfaceReady: ProviderReadiness = {
  provider: 'huggingface',
  state: 'ready',
  blocking: false,
  detail: 'ready',
  repair_instruction: 'Install Hugging Face Hub via pip install huggingface_hub.',
}

beforeEach(() => {
  vi.clearAllMocks()
})

afterEach(() => {
  cleanup()
})

describe('ResearchProviderSettings', () => {
  it('allows skipping a provider and keeps the app usable', async () => {
    const onSkip = vi.fn()
    render(<ResearchProviderSettings readiness={[colabNotInstalled]} onRepair={vi.fn()} onSkip={onSkip} />)
    await userEvent.click(screen.getByRole('button', { name: /skip colab/i }))
    expect(onSkip).toHaveBeenCalledWith('colab')
    // app remains usable — component still renders, no error boundary
    expect(screen.getByTestId('provider-colab')).toBeTruthy()
  })

  it('shows 4 states: Not installed, Needs auth, Ready, Verification failed', () => {
    const onSkip = vi.fn()
    const onRepair = vi.fn()
    render(
      <ResearchProviderSettings
        readiness={[colabNotInstalled, modalNeedsAuth, localReady, wandbVerificationFailed]}
        onRepair={onRepair}
        onSkip={onSkip}
      />
    )
    expect(screen.getByText('Not installed')).toBeTruthy()
    expect(screen.getByText('Needs auth')).toBeTruthy()
    // Ready appears possibly multiple times, ensure at least one
    expect(screen.getAllByText('Ready').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('Verification failed')).toBeTruthy()
  })

  it('skip leaves local execution available', async () => {
    const onSkip = vi.fn()
    const onRepair = vi.fn()
    render(
      <ResearchProviderSettings
        readiness={[localReady, colabNotInstalled, modalNeedsAuth]}
        onRepair={onRepair}
        onSkip={onSkip}
      />
    )
    // local should be visible and ready before skip
    expect(screen.getByTestId('provider-local')).toBeTruthy()
    expect(screen.getAllByText('Ready').length).toBeGreaterThanOrEqual(1)
    // skip colab
    await userEvent.click(screen.getByRole('button', { name: /skip colab/i }))
    expect(onSkip).toHaveBeenCalledWith('colab')
    // after skip, local still present and app usable — local not disabled
    expect(screen.getByTestId('provider-local')).toBeTruthy()
    // local row should not be disabled or marked as unavailable
    // check local still shows Ready state (not impacted by skipping colab)
    const localRow = screen.getByTestId('provider-local')
    expect(localRow.textContent).toMatch(/Ready/)
    // ensure skipping colab did not affect local's repair/skip buttons
    expect(screen.getByRole('button', { name: /repair local/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /skip local/i })).toBeTruthy()
  })

  it('repair invokes backend without exposing credentials', async () => {
    const onRepair = vi.fn()
    const onSkip = vi.fn()
    // Simulate provider with detail that might have contained a secret, but component must not expose it.
    // The readiness object itself should already be redacted (contains [REDACTED] not raw secret)
    const secretProvider: ProviderReadiness = {
      provider: 'modal',
      state: 'verification_failed',
      blocking: false,
      detail: 'failed with [REDACTED]',
      repair_instruction: 'Run modal token new ([REDACTED] hidden)',
    }
    render(<ResearchProviderSettings readiness={[secretProvider]} onRepair={onRepair} onSkip={onSkip} />)
    // rendered detail must NOT contain raw secret, only redacted
    expect(screen.getByTestId('provider-modal').textContent).not.toMatch(/secret-token/)
    expect(screen.getByTestId('provider-modal').textContent).not.toMatch(/hf_/)
    expect(screen.getByTestId('provider-modal').textContent).toMatch(/\[REDACTED\]/)
    // repair button should invoke backend with provider name only, not credentials
    await userEvent.click(screen.getByRole('button', { name: /repair modal/i }))
    expect(onRepair).toHaveBeenCalledWith('modal')
    expect(onRepair).toHaveBeenCalledTimes(1)
    // ensure repair call arg is just provider string, not object containing secret
    const arg = onRepair.mock.calls[0][0]
    expect(typeof arg).toBe('string')
    expect(arg).toBe('modal')
  })

  it('renders each provider with repair and skip actions and no credential leakage', () => {
    const onRepair = vi.fn()
    const onSkip = vi.fn()
    render(
      <ResearchProviderSettings
        readiness={[localReady, colabNotInstalled, modalNeedsAuth, wandbVerificationFailed, huggingfaceReady]}
        onRepair={onRepair}
        onSkip={onSkip}
      />
    )
    for (const p of ['local', 'colab', 'modal', 'wandb', 'huggingface']) {
      expect(screen.getByTestId(`provider-${p}`)).toBeTruthy()
      expect(screen.getByRole('button', { name: new RegExp(`skip ${p}`, 'i') })).toBeTruthy()
      expect(screen.getByRole('button', { name: new RegExp(`repair ${p}`, 'i') })).toBeTruthy()
    }
    // ensure no raw token patterns leak in rendered output
    const containerText = document.body.textContent ?? ''
    expect(containerText).not.toMatch(/hf_[A-Za-z0-9]/)
    expect(containerText).not.toMatch(/sk-[A-Za-z0-9]/)
  })

  it('keeps app usable when all providers are not_installed (local remains skippable not fatal)', () => {
    const onSkip = vi.fn()
    const onRepair = vi.fn()
    const allNotInstalled: ProviderReadiness[] = [
      { provider: 'local', state: 'not_installed', blocking: false, detail: 'not installed, skippable', repair_instruction: 'Local fallback via uv sync.' },
      { provider: 'modal', state: 'not_installed', blocking: false, detail: 'not installed, skippable', repair_instruction: 'Install modal.' },
      { provider: 'colab', state: 'not_installed', blocking: false, detail: 'not installed, skippable', repair_instruction: 'Install colab.' },
      { provider: 'wandb', state: 'not_installed', blocking: false, detail: 'not installed, skippable', repair_instruction: 'Install wandb.' },
      { provider: 'huggingface', state: 'not_installed', blocking: false, detail: 'not installed, skippable', repair_instruction: 'Install hf.' },
    ]
    render(<ResearchProviderSettings readiness={allNotInstalled} onRepair={onRepair} onSkip={onSkip} />)
    // all 5 should render, with Not installed label
    expect(screen.getAllByText('Not installed').length).toBe(5)
    // skipping any should not disable others, app still usable
    expect(screen.getByTestId('provider-local')).toBeTruthy()
  })
})
