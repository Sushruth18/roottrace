import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'

/**
 * The Gemini model, as plain text. /api/health does not report one, so the
 * model comes from the open incident's latest investigation (its llm_calls);
 * with none known, nothing is shown.
 */
export function ModelBadge({ model }: { model?: string | null }) {
  if (!model) return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="mr-2 text-[14px] font-semibold max-sm:order-4 max-sm:w-full max-sm:pt-1">Gemini: {model}</span>
      </TooltipTrigger>
      <TooltipContent>Model used by this incident&apos;s latest investigation</TooltipContent>
    </Tooltip>
  )
}
