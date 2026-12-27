import type { ComponentProps } from 'react'

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { cn } from '@/lib/utils'

/**
 * The street's ruled table. On a phone street.css stacks each row into a block; the roles are written out
 * because a browser may drop a table's own once its rows are not laid out as a table.
 */
export function StreetTable({ className, ...props }: ComponentProps<typeof Table>) {
  return <Table role="table" className={cn('street-table text-base leading-[1.4]', className)} {...props} />
}

export function StreetTableHeader(props: ComponentProps<'thead'>) {
  return <TableHeader role="rowgroup" className="[&_tr]:border-b-3 [&_tr]:border-current" {...props} />
}

export function StreetTableBody(props: ComponentProps<'tbody'>) {
  return <TableBody role="rowgroup" className="[&_tr:last-child]:border-b" {...props} />
}

export function StreetTableRow({ className, ...props }: ComponentProps<'tr'>) {
  return <TableRow role="row" className={cn('border-rule hover:bg-current/5', className)} {...props} />
}

export function StreetTableHead({ className, ...props }: ComponentProps<'th'>) {
  return (
    <TableHead
      role="columnheader"
      className={cn('h-auto pt-0 pr-3.5 pb-2.5 pl-0 text-[14px] text-inherit', className)}
      {...props}
    />
  )
}

export function StreetTableCell({ className, ...props }: ComponentProps<'td'>) {
  return (
    <TableCell
      role="cell"
      className={cn('py-3.5 pr-3.5 pl-0 align-top whitespace-normal', className)}
      {...props}
    />
  )
}
