import type { CodeTrigger } from '@/types/codefix'

export function codeTriggerValue(value: CodeTrigger['value']) {
  return value === null ? 'empty' : value === '' ? '""' : String(value)
}
