import { useLayoutEffect, useRef, useState, type ReactNode } from "react"

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Button } from "@/components/ui/button"

/**
 * Accessible confirmation for destructive actions (replaces window.confirm and
 * "confirm inside a side sheet"). `onConfirm` may be async; the dialog stays open
 * and shows progress until it resolves, and closes only when it returns true/undefined.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel = "Delete",
  cancelLabel = "Cancel",
  pendingLabel = "Deleting…",
  destructive = true,
  confirmDisabled = false,
  children,
  onConfirm,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: ReactNode
  description?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  pendingLabel?: string
  destructive?: boolean
  confirmDisabled?: boolean
  /** Optional form controls rendered between the description and the buttons. */
  children?: ReactNode
  onConfirm: () => Promise<boolean | void> | boolean | void
}) {
  const [pending, setPending] = useState(false)
  const returnTo = useRef<HTMLElement | null>(null)
  // Layout effect: runs before Radix's FocusScope (a passive effect) moves focus into the dialog.
  useLayoutEffect(() => {
    if (!open) return
    const active = document.activeElement
    returnTo.current = active instanceof HTMLElement && active !== document.body ? active : null
  }, [open])

  const handleConfirm = async () => {
    setPending(true)
    try {
      const ok = await onConfirm()
      if (ok !== false) onOpenChange(false)
    } finally {
      setPending(false)
    }
  }

  return (
    <AlertDialog open={open} onOpenChange={(o) => !pending && onOpenChange(o)}>
      <AlertDialogContent
        onCloseAutoFocus={(e) => {
          const el = returnTo.current
          if (el?.isConnected) {
            e.preventDefault()
            el.focus()
          }
        }}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          {description && <AlertDialogDescription>{description}</AlertDialogDescription>}
        </AlertDialogHeader>
        {children}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={pending}>{cancelLabel}</AlertDialogCancel>
          <Button variant={destructive ? "destructive" : "default"} onClick={handleConfirm} disabled={pending || confirmDisabled}>
            {pending ? pendingLabel : confirmLabel}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
