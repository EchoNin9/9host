"use client"

import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { signUp } from "aws-amplify/auth"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { AuthLayout, authLinkClass, LegalLink, PRIVACY_URL, TERMS_URL } from "@/components/auth-layout"
import { FormField, Notice } from "@/components/page"
import { normalizeEmail } from "@/lib/auth-input"

export function Signup() {
  const navigate = useNavigate()
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    // The pool is case-sensitive on email: always store it lowercased (JIN-181).
    const username = normalizeEmail(email)
    try {
      await signUp({
        username,
        password,
        options: {
          userAttributes: {
            email: username,
          },
        },
      })
      navigate("/auth/confirm", { state: { email: username } })
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign up failed")
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthLayout
      backLink
      title="Create your account"
      description="Host your sites on echo9.net, then bring your own domain."
      footer={
        <p>
          Already have an account?{" "}
          <Link to="/login" className={authLinkClass}>
            Sign in
          </Link>
        </p>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && <Notice tone="danger">{error}</Notice>}
        <FormField label="Email" htmlFor="email">
          <Input
            id="email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            autoFocus
          />
        </FormField>
        <FormField label="Password" htmlFor="password" hint="At least 8 characters.">
          <Input
            id="password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </FormField>
        <Button type="submit" className="w-full" disabled={loading}>
          {loading ? "Creating account…" : "Create account"}
        </Button>
        {/* JIN-167: assent is this sentence (owner decision), no checkbox. leading-11 matches the 44 px link boxes so the lines stay evenly spaced. */}
        <p data-testid="signup-assent" className="text-center text-sm leading-11 text-muted-foreground">
          By creating an account you agree to the <LegalLink href={TERMS_URL}>Terms of Service</LegalLink> and
          acknowledge the <LegalLink href={PRIVACY_URL}>Privacy Policy</LegalLink>.
        </p>
      </form>
    </AuthLayout>
  )
}
