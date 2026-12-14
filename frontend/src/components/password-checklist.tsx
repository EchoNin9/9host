/** JIN-181: live checklist of the Cognito password policy. Met/unmet is icon + text, never colour alone. */

import { CheckCircle2, Circle, XCircle } from "lucide-react"

import { POLICY_RULES } from "@/lib/password-policy"
import { cn } from "@/lib/utils"

export function PasswordChecklist({
  id,
  password,
  highlightUnmet = false,
}: {
  id: string
  password: string
  /** After a failed submit, unmet rules turn red with a cross. */
  highlightUnmet?: boolean
}) {
  return (
    <ul id={id} aria-label="Password requirements" className="grid gap-1 pt-0.5 text-xs sm:grid-cols-2">
      {POLICY_RULES.map((rule) => {
        const met = rule.test(password)
        const Icon = met ? CheckCircle2 : highlightUnmet ? XCircle : Circle
        return (
          <li
            key={rule.id}
            data-rule={rule.id}
            data-met={met}
            className={cn(
              "flex items-center gap-1.5",
              met ? "text-foreground" : highlightUnmet ? "text-destructive" : "text-muted-foreground"
            )}
          >
            <Icon className={cn("size-3.5 shrink-0", met && "text-success")} aria-hidden />
            <span>{rule.label}</span>
            <span className="sr-only">{met ? "(done)" : "(not yet)"}</span>
          </li>
        )
      })}
    </ul>
  )
}
