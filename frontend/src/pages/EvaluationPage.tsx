import { PageHeader } from '@/components/layout/PageHeader'
import { PlaceholderPanel } from '@/components/layout/PlaceholderPanel'

export function EvaluationPage() {
  return (
    <>
      <PageHeader title="Evaluation" subtitle="RootTrace vs baselines on recorded incidents." />
      <div className="grid gap-6">
        <PlaceholderPanel title="Summary" note="SummaryTable: accuracy per system" />
        <PlaceholderPanel title="Runs" note="RunTable: one row per recorded run" />
        <PlaceholderPanel title="Failures" note="FailureList: misses and wrong citations" />
      </div>
    </>
  )
}
