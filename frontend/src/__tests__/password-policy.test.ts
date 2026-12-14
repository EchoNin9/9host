/** JIN-181: the client mirror of the Cognito password policy, pinned to infra/cognito.tf. */
import fs from "node:fs"
import path from "node:path"
import { describe, expect, it } from "vitest"

import { authErrorName, normalizeEmail } from "@/lib/auth-input"
import { checkPassword, PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, POLICY_RULES } from "@/lib/password-policy"

const unmetIds = (pw: string) => checkPassword(pw).unmet.map((r) => r.id)

describe("checkPassword", () => {
  it("has the four policy rules", () => {
    expect(POLICY_RULES.map((r) => r.id)).toEqual(["length", "lower", "upper", "number"])
  })

  it("accepts a password meeting every rule, symbols optional", () => {
    expect(checkPassword("Abcdefg1").ok).toBe(true)
    expect(checkPassword("Abc def 1").ok).toBe(true) // inner spaces are fine
  })

  it("reports each unmet rule", () => {
    expect(unmetIds("")).toEqual(["length", "lower", "upper", "number"])
    expect(unmetIds("abcdefg1")).toEqual(["upper"])
    expect(unmetIds("ABCDEFG1")).toEqual(["lower"])
    expect(unmetIds("Abcdefgh")).toEqual(["number"])
    expect(unmetIds("Abcdef1")).toEqual(["length"])
  })

  it("flags leading or trailing whitespace without trimming", () => {
    expect(checkPassword("Abcdefg1 ")).toMatchObject({ edgeWhitespace: true, ok: false })
    expect(checkPassword(" Abcdefg1")).toMatchObject({ edgeWhitespace: true, ok: false })
    expect(checkPassword("\tAbcdefg1")).toMatchObject({ edgeWhitespace: true, ok: false })
  })

  it("allows exactly 256 characters and rejects 257", () => {
    const at = "Aa1" + "x".repeat(PASSWORD_MAX_LENGTH - 3)
    expect(at.length).toBe(256)
    expect(checkPassword(at).ok).toBe(true)
    expect(checkPassword(at + "x")).toMatchObject({ tooLong: true, ok: false })
  })
})

describe("cognito.tf pin", () => {
  const tf = fs.readFileSync(path.resolve(import.meta.dirname, "../../../infra/cognito.tf"), "utf8")
  const block = tf.match(/password_policy\s*\{([^}]*)\}/)?.[1] ?? ""
  const value = (key: string) => block.match(new RegExp(`${key}\\s*=\\s*(\\S+)`))?.[1]

  it("matches the pool's password_policy", () => {
    expect(block).not.toBe("")
    expect(Number(value("minimum_length"))).toBe(PASSWORD_MIN_LENGTH)
    expect(value("require_lowercase")).toBe("true")
    expect(value("require_uppercase")).toBe("true")
    expect(value("require_numbers")).toBe("true")
    // The client has no symbol rule; if the pool starts requiring symbols this must change too.
    expect(value("require_symbols")).toBe("false")
  })
})

describe("auth-input", () => {
  it("normalizeEmail trims and lowercases", () => {
    expect(normalizeEmail(" Adam@X.io ")).toBe("adam@x.io")
  })

  it("authErrorName duck-types err.name", () => {
    expect(authErrorName({ name: "CodeMismatchException" })).toBe("CodeMismatchException")
    expect(authErrorName(Object.assign(new Error("x"), { name: "NetworkError" }))).toBe("NetworkError")
    expect(authErrorName(null)).toBeUndefined()
    expect(authErrorName({ name: 3 })).toBeUndefined()
    expect(authErrorName("boom")).toBeUndefined()
  })
})
