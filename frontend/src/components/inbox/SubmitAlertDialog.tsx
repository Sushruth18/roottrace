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
import { usePostAlert } from '@/lib/queries'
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
      toast.success(`Alert ${response.alert.id} attached to ${response.incident_id}`)
      resetForm()
      setOpen(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to submit alert')
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">Submit alert</Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Submit alert</DialogTitle>
          <DialogDescription>
            Inject a synthetic or webhook alert into the RootTrace inbox.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="grid gap-4">
          <div className="grid gap-2">
            <Label htmlFor="alert-name">Alert name</Label>
            <Input
              id="alert-name"
              placeholder="HighErrorRate"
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
                    <SelectItem key={svc} value={svc}>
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
                      {sev}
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
            <Label htmlFor="alert-starts-at">Starts at (optional ISO-8601)</Label>
            <Input
              id="alert-starts-at"
              placeholder="2026-12-02T15:00:00Z"
              value={startsAt}
              onChange={(e) => setStartsAt(e.target.value)}
              className="font-mono"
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
              {postAlertMutation.isPending ? 'Submitting...' : 'Submit alert'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
