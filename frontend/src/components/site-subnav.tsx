/**
 * The site sub-nav (JIN-192 E1): Pages · Posts · Events · Media · Style · Template · Menu ·
 * Header & footer, on every site page, tenant and superadmin alike (links are built from the
 * scope's basePath).
 *
 * Subordinate to the page: small text links with a filled pill for the current one, no icons and
 * no underline (so it doesn't read as the superadmin "Tenant sections" tabs above it).
 *
 * Both variants are rendered and a container query shows one: a single row (never wraps) when the
 * content column is at least ROW_MIN wide, else a full-width 44 px "Site section: X" trigger that
 * opens a menu of the same eight links. ROW_MIN is the row's measured width plus margin (see the
 * JIN-192 PR): the column width, not the viewport, decides, so a collapsed sidebar counts.
 */
import { Link, useLocation, useParams } from "react-router-dom"
import { Check, ChevronDown } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useTenantScope } from "@/context/tenant-scope-context"
import { activeSection, SITE_SECTIONS } from "@/lib/site-sections"
import { cn } from "@/lib/utils"

/**
 * Container width from which the one-line row is shown. Measured in Chromium (JIN-192): the row is
 * 612 px (38.25rem) at max-content with the widest label active; 41rem leaves ~44 px for a
 * fallback font and keeps it on one line. Content columns: 744 and 1024 ≈ 695 px (row);
 * 768–1000 with the sidebar open, 390 and 320 are under it (menu).
 */
const ROW_CLASS = "@min-[41rem]:flex"
const MENU_CLASS = "@min-[41rem]:hidden"

export function SiteSubNav({ className }: { className?: string }) {
  const { basePath } = useTenantScope()
  const { siteId = "" } = useParams<{ siteId: string }>()
  const { pathname, search } = useLocation()
  const current = activeSection(pathname, search)
  const items = SITE_SECTIONS.map((s) => ({ ...s, to: s.path(basePath, siteId), active: s.id === current?.id }))

  return (
    <div data-slot="site-subnav" className={cn("@container", className)}>
      <nav aria-label="Site sections">
        <ul className={cn("hidden flex-nowrap items-center gap-1", ROW_CLASS)}>
          {items.map((s) => (
            <li key={s.id} className="shrink-0">
              <Link
                to={s.to}
                aria-current={s.active ? "page" : undefined}
                className={cn(
                  "inline-flex items-center rounded-md px-3 py-1.5 text-sm whitespace-nowrap transition-colors outline-none pointer-coarse:min-h-11",
                  "focus-visible:ring-2 focus-visible:ring-ring/80 focus-visible:ring-offset-1 focus-visible:ring-offset-background",
                  s.active
                    ? "bg-muted font-medium text-foreground"
                    : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                )}
              >
                {s.label}
              </Link>
            </li>
          ))}
        </ul>
        <div className={MENU_CLASS}>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="outline"
                className="h-11 w-full justify-between font-normal"
                aria-label={`Site section: ${current?.label ?? "choose"}`}
              >
                <span className="truncate">
                  <span className="text-muted-foreground">Site section:</span>{" "}
                  <span className="font-medium">{current?.label ?? "Choose"}</span>
                </span>
                <ChevronDown className="text-muted-foreground" aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-(--radix-dropdown-menu-trigger-width)">
              {items.map((s) => (
                <DropdownMenuItem key={s.id} asChild className="min-h-11">
                  <Link to={s.to} aria-current={s.active ? "page" : undefined} className={cn(s.active && "font-medium")}>
                    <span className="flex-1">{s.label}</span>
                    {s.active && <Check className="text-foreground" aria-hidden />}
                  </Link>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </nav>
    </div>
  )
}
