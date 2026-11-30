import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

/** Model in use for investigations. Filled from the API later; "—" until then. */
export function ModelBadge({ model }: { model?: string | null }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant="outline" className="border-ai/50 font-mono text-xs text-ai">
          model: {model ?? '—'}
        </Badge>
      </TooltipTrigger>
      <TooltipContent>Gemini model used for investigations (from the backend)</TooltipContent>
    </Tooltip>
  )
}
