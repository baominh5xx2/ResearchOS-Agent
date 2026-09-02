/**
 * Research provider settings — Plan08 Task2.
 *
 * Shows per-provider readiness (Not installed, Needs auth, Ready, Verification failed)
 * Each provider is independently skippable (blocking is always False for not_installed).
 * Skip leaves local execution available; repair invokes backend readiness action without
 * exposing credentials (onRepair called with provider id only).
 *
 * This panel is exposed through existing Settings composition via apps/desktop/src/app/contrib/wiring.tsx
 * (see wiring.tsx re-export). It never navigates or focuses UI on notification; it only
 * renders readiness and forwards user intent via onSkip/onRepair callbacks.
 */

export type ProviderState = 'not_installed' | 'needs_auth' | 'ready' | 'verification_failed'

export interface ProviderReadiness {
  provider: string
  state: ProviderState
  blocking: boolean
  detail: string
  repair_instruction: string
}

export interface ResearchProviderSettingsProps {
  readiness: ProviderReadiness[]
  onRepair: (provider: string) => void
  onSkip: (provider: string) => void
}

function stateLabel(state: ProviderState): string {
  switch (state) {
    case 'not_installed':
      return 'Not installed'
    case 'needs_auth':
      return 'Needs auth'
    case 'ready':
      return 'Ready'
    case 'verification_failed':
      return 'Verification failed'
    default:
      return String(state)
  }
}

export function ResearchProviderSettings({ readiness, onRepair, onSkip }: ResearchProviderSettingsProps) {
  return (
    <div data-testid="research-provider-settings" className="grid gap-3">
      {readiness.length === 0 ? (
        <p className="text-sm text-muted-foreground">No providers configured.</p>
      ) : null}
      {readiness.map((p) => (
        <div
          key={p.provider}
          data-testid={`provider-${p.provider}`}
          className="grid gap-2 rounded-md border p-3"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium capitalize" data-testid={`provider-name-${p.provider}`}>
              {p.provider}
            </span>
            <span className="text-sm text-muted-foreground" data-testid={`provider-state-${p.provider}`}>
              {stateLabel(p.state)}
            </span>
          </div>
          <p className="text-xs text-muted-foreground" data-testid={`provider-detail-${p.provider}`}>
            {p.detail}
          </p>
          <p className="text-xs text-muted-foreground" data-testid={`provider-repair-${p.provider}`}>
            {p.repair_instruction}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              aria-label={`Skip ${p.provider}`}
              onClick={() => onSkip(p.provider)}
              className="rounded border px-2 py-1 text-sm"
            >
              Skip {p.provider}
            </button>
            <button
              type="button"
              aria-label={`Repair ${p.provider}`}
              onClick={() => onRepair(p.provider)}
              className="rounded border px-2 py-1 text-sm"
            >
              Repair {p.provider}
            </button>
          </div>
        </div>
      ))}
    </div>
  )
}

// Default export for lazy consumers if needed
export default ResearchProviderSettings
