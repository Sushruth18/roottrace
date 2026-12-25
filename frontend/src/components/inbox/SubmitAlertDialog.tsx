import { useState, type FormEvent } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { PRODUCT_NAME } from '@/lib/brand'
import { usePostAlert } from '@/lib/queries'
import { SEVERITY_LABELS } from '@/lib/statusStyles'
import { SERVICES, type AlertSeverity, type Service } from '@/types/domain'

const SEVERITIES: readonly AlertSeverity[] = ['critical', 'warning', 'info'] as const

export function SubmitAlertDialog() {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [service, setService] = useState<Service>('payment')
  const [severity, setSeverity] = useState<AlertSeverity>('critical')
  const [description, setDescription] = useState('')
  const [startsAt, setStartsAt] = useState('')

  const postAlertMutation = usePostAlert()

  const resetForm = () => {
    setName('')
    setService('payment')
    setSeverity('critical')
    setDescription('')
    setStartsAt('')
  }

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const trimmedName = name.trim()
    const trimmedDescription = description.trim()
    if (!trimmedName || !trimmedDescription) return

    try {
      const response = await postAlertMutation.mutateAsync({
        name: trimmedName,
        service,
        severity,
        description: trimmedDescription,
        starts_at: startsAt.trim() || undefined,
      })
      toast.success(`Alert ${response.alert.id} added to ${response.incident_id}`)
      resetForm()
      setOpen(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'The alert was not added')
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="line" size="street">
          Add alert
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add an alert</DialogTitle>
          <DialogDescription>
            {PRODUCT_NAME} groups it into an incident like any other alert.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="grid gap-4">
          <div className="grid gap-2">
            <Label htmlFor="alert-name">Alert name</Label>
            <Input
              id="alert-name"
              name="alertname"
              placeholder="HighErrorRate"
              autoComplete="off"
              spellCheck={false}
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div className="grid gap-2">
              <Label htmlFor="alert-service">Service</Label>
              <Select value={service} onValueChange={(v) => setService(v as Service)}>
                <SelectTrigger id="alert-service" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SERVICES.map((svc) => (
                    <SelectItem key={svc} value={svc} translate="no">
                      {svc}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="grid gap-2">
              <Label htmlFor="alert-severity">Severity</Label>
              <Select value={severity} onValueChange={(v) => setSeverity(v as AlertSeverity)}>
                <SelectTrigger id="alert-severity" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SEVERITIES.map((sev) => (
                    <SelectItem key={sev} value={sev}>
                      {SEVERITY_LABELS[sev]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="grid gap-2">
            <Label htmlFor="alert-description">Description</Label>
            <Textarea
              id="alert-description"
              placeholder="payment 5xx ratio exceeded 10% for 2m"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              required
            />
          </div>

          <div className="grid gap-2">
            <Label htmlFor="alert-starts-at">Start time, ISO 8601 in UTC (optional)</Label>
            <Input
              id="alert-starts-at"
              name="starts_at"
              placeholder="2026-12-02T15:00:00Z"
              autoComplete="off"
              spellCheck={false}
              value={startsAt}
              onChange={(e) => setStartsAt(e.target.value)}
            />
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => setOpen(false)}
              disabled={postAlertMutation.isPending}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={postAlertMutation.isPending || !name.trim() || !description.trim()}
            >
              {postAlertMutation.isPending ? 'Adding alert…' : 'Add alert'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
