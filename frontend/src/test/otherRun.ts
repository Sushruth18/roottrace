import { INC17 } from '@/landing/inc0017'
import type { RunFacts } from '@/landing/story'

/**
 * INC-0017's facts with every value the run's drawing reads changed, as the facts file would hold another
 * run: a new incident ID, gateway now the loudest (80%, then order 40%, payment 20%), versions 2.4.0 and 2.3.1,
 * and 45 s healthy before the recovery check passed.
 */
export function otherRun(): RunFacts {
  const ratios: Record<string, number> = { payment: 20, gateway: 80, order: 40 }
  return {
    ...INC17,
    incident: { ...INC17.incident, id: { value: 'INC-0042' } },
    alerts: INC17.alerts.map((a) => ({
      value: { ...a.value, ratioPercent: a.value.ratioPercent === null ? null : ratios[a.value.service] },
    })),
    change: { ...INC17.change, fromVersion: { value: '2.3.1' }, toVersion: { value: '2.4.0' } },
    verification: { ...INC17.verification, stableSeconds: { value: 45 } },
  }
}
