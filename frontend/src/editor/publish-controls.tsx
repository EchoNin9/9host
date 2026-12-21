/**
 * Page editor publishing controls (JIN-193): the live badge, the one primary Publish button with
 * its "More" menu (Unpublish), and the confirm dialog. Presentational only: the page editor owns
 * the save/publish flow and passes state in.
 *
 * A gated Publish (no permission, no template) stays focusable with `aria-disabled`, so keyboard
 * and screen-reader users reach it and hear why; the reason is also visible text next to it (no
 * hover-only tooltip), so it works on touch.
 */
import { useId } from "react"
import { MoreHorizontal, Send } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/confirm-dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { cn } from "@/lib/utils"
import type { LiveState } from "@/editor/live-state"

export function LiveBadge({ state, className }: { state: LiveState; className?: string }) {
  return (
    <Badge tone={state.tone} dot className={className} data-live-state={state.kind}>
      {state.label}
    </Badge>
  )
}

export type PublishAction = "publish" | "unpublish"

export function PublishControls({
  canPublish,
  hasTemplate,
  pagePublished,
  busy,
  blocked,
  onRequest,
  className,
  compact = false,
}: {
  canPublish: boolean
  hasTemplate: boolean
  /** The page's saved status is PUBLISHED: offer Unpublish in the More menu. */
  pagePublished: boolean
  /** A publish or unpublish is running. */
  busy: PublishAction | null
  /** Something else stops publishing for now (a conflict, a preview being built). */
  blocked: boolean
  onRequest: (action: PublishAction) => void
  className?: string
  /** The narrow-screen bar: a little more room per control. */
  compact?: boolean
}) {
  const reasonId = useId()
  const reason = !canPublish
    ? "Only admins and managers can publish"
    : !hasTemplate
      ? "Choose a template for this site before publishing"
      : null
  const gated = reason !== null
  const disabled = !gated && (busy !== null || blocked)
  return (
    // Narrow: the reason goes under the buttons, right-aligned; below 640 px it wraps to their width
    // (w-0 + min-w-full: it never widens the column, JIN-366). Wide: to their left, in a fixed
    // 8.5rem column that does not shrink, so it always takes two lines rather than squeezing to one
    // word per line or pushing Publish off the header (136 px: the no-template reason's narrowest
    // two-line width, JIN-375).
    <div className={cn("flex gap-x-2 gap-y-1", compact ? "flex-col-reverse items-end" : "items-center", className)}>
      {reason && (
        <span
          id={reasonId}
          className={cn(
            "text-xs text-muted-foreground",
            compact
              ? "text-right max-sm:w-0 max-sm:min-w-full"
              : "w-[8.5rem] shrink-0 whitespace-normal text-right leading-tight text-balance"
          )}
        >
          {reason}
        </span>
      )}
      <div className="flex items-center gap-1">
        <Button
          size="sm"
          // A gated button keeps focus (aria-disabled) but must not look pressable.
          className={cn("aria-disabled:cursor-not-allowed aria-disabled:opacity-50", compact && "pointer-coarse:min-h-11")}
          aria-disabled={gated || undefined}
          aria-describedby={reason ? reasonId : undefined}
          disabled={disabled}
          data-gated={gated || undefined}
          onClick={() => {
            if (!gated) onRequest("publish")
          }}
        >
          <Send className="size-4" aria-hidden />
          {busy === "publish" ? "Publishing…" : busy === "unpublish" ? "Unpublishing…" : "Publish"}
        </Button>
        {/* Unpublish has the same gate; a menu holding only a disabled item is noise, so hide it. */}
        {pagePublished && !gated && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                size="sm"
                variant="outline"
                className={cn("px-2", compact && "pointer-coarse:min-h-11 pointer-coarse:min-w-11")}
                aria-label="More publish options"
                disabled={disabled}
              >
                <MoreHorizontal className="size-4" aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => onRequest("unpublish")}>
                Unpublish this page
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </div>
  )
}

export function PublishDialog({
  action,
  firstPublish,
  onOpenChange,
  onConfirm,
}: {
  action: PublishAction | null
  /** The site has never been published: say it goes online for the first time. */
  firstPublish: boolean
  onOpenChange: (open: boolean) => void
  onConfirm: (action: PublishAction) => void
}) {
  const unpublish = action === "unpublish"
  return (
    <ConfirmDialog
      open={action !== null}
      onOpenChange={onOpenChange}
      title={unpublish ? "Unpublish this page?" : "Publish this page?"}
      description={
        unpublish
          ? "This marks the page as a draft and publishes the site now, so the page comes off the live site."
          : "This marks the page as published and publishes the site now."
      }
      confirmLabel={unpublish ? "Unpublish now" : "Publish now"}
      pendingLabel={unpublish ? "Unpublishing…" : "Publishing…"}
      destructive={unpublish}
      onConfirm={() => {
        if (action) onConfirm(action)
      }}
    >
      <div className="space-y-2 text-sm">
        {firstPublish && !unpublish && (
          <p className="font-medium text-foreground">This puts the site online for the first time.</p>
        )}
        <p className="rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-foreground">
          Every other unpublished change on this site goes live too, not just this page.
        </p>
      </div>
    </ConfirmDialog>
  )
}
