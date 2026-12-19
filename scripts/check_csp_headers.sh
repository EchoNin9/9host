#!/usr/bin/env bash
# JIN-135 (CSP rollout plan rev 3, §7.4): post-deploy Content-Security-Policy header check.
# Public curl only (no AWS access needed). Run it after the "Deploy Staging" run that CONTAINS the
# merge commit has finished: gh run list --workflow "Deploy Staging" --branch develop, and check the
# run's head SHA is the merge commit or a descendant of it.
#
# Usage: scripts/check_csp_headers.sh <phase>
#   phase: none | pr-a | pr-b | pr-c | pr-d
#     none  no CSP header on any surface (baseline / after a full rollback)
#     pr-a  app_stage report-only, prod app none, sites + /preview + landing report-only
#     pr-b  app_stage report-only, prod app none, sites + /preview + landing enforcing
#     pr-c  app_stage enforcing (no transitional hosts), prod app report-only (with them), sites enforcing
#     pr-d  everything enforcing, no transitional hosts anywhere
# Env:
#   SITE_HOST    a live tenant site on *.echo9.net   (default jinks4.echo9.net)
#   CUSTOM_HOST  a custom-domain site                (default jinks.ca)
#   STAGE_RSMS   pr-a/pr-b: 1 if app_stage still allows https://rsms.me (PR-0b not yet on stage), else 0 (default 0;
#                PR-0b (#67) is live on stage)
#   CHECK_CSP_FETCH  test hook: a command run as `$CHECK_CSP_FETCH <url>` that prints raw response headers
#   MAX_WAIT     seconds to keep retrying for CloudFront propagation (default 600); RETRY_EVERY (default 30)
set -uo pipefail

PHASE="${1:-}"
SITE_HOST="${SITE_HOST:-jinks4.echo9.net}"
CUSTOM_HOST="${CUSTOM_HOST:-jinks.ca}"
STAGE_RSMS="${STAGE_RSMS:-0}"
MAX_WAIT="${MAX_WAIT:-600}"
RETRY_EVERY="${RETRY_EVERY:-30}"

GFONTS_RE='fonts\.googleapis\.com|fonts\.gstatic\.com'
RSMS_RE='https://rsms\.me'
API_RE="style-src [^;]*https://[a-z0-9]+\.execute-api\.[a-z0-9-]+\.amazonaws\.com"

# surface -> expected mode per phase: off | ro | enf
mode_for() { # $1 surface (app_stage|app|site|landing)
  case "$PHASE:$1" in
    none:*) echo off ;;
    pr-a:app_stage|pr-b:app_stage) echo ro ;;
    pr-a:app|pr-b:app) echo off ;;
    pr-a:site|pr-a:landing) echo ro ;;
    pr-b:site|pr-b:landing|pr-c:site|pr-c:landing|pr-d:*) echo enf ;;
    pr-c:app_stage) echo enf ;;
    pr-c:app) echo ro ;;
    *) echo "unknown" ;;
  esac
}

case "$PHASE" in none|pr-a|pr-b|pr-c|pr-d) ;; *) sed -n '2,22p' "$0"; exit 2 ;; esac

# Prints "<status>US<CSP>US<CSP-Report-Only>" for a URL (GET, no redirects followed). US is the ASCII unit
# separator: not IFS whitespace, so an empty field is kept (a tab would collapse and shift the fields).
fetch() {
  local h
  if [ -n "${CHECK_CSP_FETCH:-}" ]; then
    h="$($CHECK_CSP_FETCH "$1" | tr -d '\r')" || return 1
  else
    h="$(curl -sS -m 20 -o /dev/null -D - -A 'Mozilla/5.0 (check_csp_headers)' "$1" 2>/dev/null | tr -d '\r')" || return 1
  fi
  printf '%s\037%s\037%s\n' \
    "$(printf '%s\n' "$h" | awk 'NR==1{print $2}')" \
    "$(printf '%s\n' "$h" | grep -i '^content-security-policy:' | tail -1 | cut -d' ' -f2-)" \
    "$(printf '%s\n' "$h" | grep -i '^content-security-policy-report-only:' | tail -1 | cut -d' ' -f2-)"
}

# check <label> <url> <surface> <kind: app_stage|app|site|preview|landing>; prints problems, returns 0 if none.
check() {
  local label="$1" url="$2" surface="$3" kind="$4" mode status csp ro value problems=()
  mode="$(mode_for "$surface")"
  IFS=$'\037' read -r status csp ro < <(fetch "$url") || { echo "  $label: fetch failed"; return 1; }
  [ -n "$status" ] || { echo "  $label: no response"; return 1; }
  case "$mode" in
    off) [ -z "$csp" ] || problems+=("unexpected Content-Security-Policy")
         [ -z "$ro" ] || problems+=("unexpected Content-Security-Policy-Report-Only") ;;
    ro)  [ -z "$csp" ] || problems+=("enforcing header present, expected report-only")
         [ -n "$ro" ] || problems+=("Content-Security-Policy-Report-Only missing") ; value="$ro" ;;
    enf) [ -n "$csp" ] || problems+=("Content-Security-Policy missing")
         [ -z "$ro" ] || problems+=("Report-Only header still present") ; value="$csp" ;;
  esac
  if [ "$mode" != off ] && [ -n "${value:-}" ]; then
    grep -Eq 'report-(uri|to)' <<<"$value" && problems+=("report-uri/report-to present")
    grep -q "object-src 'none'" <<<"$value" || problems+=("object-src 'none' missing")
    case "$kind" in
      app_stage|app)
        grep -q "script-src 'self';" <<<"$value" || problems+=("script-src is not 'self'")
        grep -q "frame-ancestors 'none'" <<<"$value" || problems+=("frame-ancestors is not 'none'")
        grep -Eq "$API_RE" <<<"$value" || problems+=("API host missing from style-src")
        local want_gf=0 want_rsms=0
        if [ "$kind" = app ] && [ "$mode" = ro ]; then want_gf=1; want_rsms=1; fi
        if [ "$kind" = app_stage ] && { [ "$PHASE" = pr-a ] || [ "$PHASE" = pr-b ]; }; then want_rsms="$STAGE_RSMS"; fi
        if grep -Eq "$GFONTS_RE" <<<"$value"; then [ $want_gf = 1 ] || problems+=("Google Fonts host present"); else [ $want_gf = 0 ] || problems+=("Google Fonts host missing"); fi
        if grep -Eq "$RSMS_RE" <<<"$value"; then [ "$want_rsms" = 1 ] || problems+=("rsms.me present"); else [ "$want_rsms" = 0 ] || problems+=("rsms.me missing"); fi ;;
      site)
        grep -q "script-src 'none';" <<<"$value" || problems+=("script-src is not 'none'")
        grep -q "frame-ancestors 'self'" <<<"$value" || problems+=("frame-ancestors is not 'self'") ;;
      preview)
        grep -Eq "script-src 'sha256-[A-Za-z0-9+/]{43}=';" <<<"$value" || problems+=("script-src is not a single sha256 hash")
        grep -q "frame-ancestors 'self'" <<<"$value" || problems+=("frame-ancestors is not 'self'") ;;
      landing)
        grep -q "script-src 'none';" <<<"$value" || problems+=("script-src is not 'none'")
        grep -q "frame-ancestors 'none'" <<<"$value" || problems+=("frame-ancestors is not 'none'")
        grep -Eq "$GFONTS_RE" <<<"$value" && problems+=("Google Fonts host present") ;;
    esac
  fi
  if [ ${#problems[@]} -eq 0 ]; then
    echo "  ok    $label [$status] mode=$mode"
    return 0
  fi
  echo "  FAIL  $label [$status] mode=$mode: $(IFS=';'; echo "${problems[*]}")"
  [ -n "$csp" ] && echo "        Content-Security-Policy: $csp"
  [ -n "$ro" ] && echo "        Content-Security-Policy-Report-Only: $ro"
  return 1
}

TARGETS=(
  "stage.echo9.net|https://stage.echo9.net/|app_stage|app_stage"
  "app.echo9.net|https://app.echo9.net/|app|app"
  "$SITE_HOST /|https://$SITE_HOST/|site|site"
  "$SITE_HOST /preview (no token)|https://$SITE_HOST/preview/|site|preview"
  "$CUSTOM_HOST /|https://$CUSTOM_HOST/|site|site"
  "echo9.net|https://echo9.net/|landing|landing"
  "www.echo9.net|https://www.echo9.net/|landing|landing"
  "preview.echo9.net|https://preview.echo9.net/|landing|landing"
)

deadline=$(( $(date +%s) + MAX_WAIT ))
attempt=1
while :; do
  echo "check_csp_headers phase=$PHASE attempt=$attempt $(date -u +%FT%TZ)"
  failed=0
  for t in "${TARGETS[@]}"; do
    IFS='|' read -r label url surface kind <<<"$t"
    check "$label" "$url" "$surface" "$kind" || failed=1
  done
  if [ $failed = 0 ]; then echo "PASS ($PHASE)"; exit 0; fi
  if [ "$(date +%s)" -ge "$deadline" ]; then echo "FAIL ($PHASE) after ${MAX_WAIT}s"; exit 1; fi
  attempt=$((attempt + 1))
  sleep "$RETRY_EVERY"
done
