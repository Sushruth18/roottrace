import { PageHeader } from '@/components/layout/PageHeader'
import { PlaceholderPanel } from '@/components/layout/PlaceholderPanel'

export function AuditPage() {
  return (
    <>
      <PageHeader title="Audit" subtitle="Every review, approval and action, with who and when." />
      <PlaceholderPanel title="Audit log" note="AuditTable" className="flex-1" />
    </>
  )
}
