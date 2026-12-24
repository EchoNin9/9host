# ------------------------------------------------------------------------------
# CloudFront distributions (T-08 edge split, docs/SPEC.md §3 Module 1A):
#   Admin SPA ("frontend"):  staging    -> stage.{domain}
#                            production -> app.{domain}
#   Public Sites & Landing:  sites      -> *.{domain}, {landing}, www.{landing}
# S3 origins with OAC. ACM certs (us-east-1). Admin SPA routing via cf-spa-routing.js.
# The Admin SPA calls API Gateway directly (VITE_API_URL), so there is no /api/* behavior.
# ------------------------------------------------------------------------------

# Origin Access Control — CloudFront accesses S3 via SigV4 (no public bucket)
resource "aws_cloudfront_origin_access_control" "frontend" {
  name                              = "9host-frontend-oac"
  description                       = "OAC for 9host frontend S3 buckets"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# ------------------------------------------------------------------------------
# Staging: stage.echo9.net
# ------------------------------------------------------------------------------
resource "aws_cloudfront_distribution" "staging" {
  provider = aws.us_east_1

  enabled             = true
  is_ipv6_enabled     = true
  comment             = "9host staging frontend"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"
  wait_for_deployment = false

  aliases = [for d in var.domains : "stage.${d}"]

  origin {
    domain_name              = aws_s3_bucket.frontend_staging.bucket_regional_domain_name
    origin_id                = "S3-9host-frontend-staging"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # Task 8.1: Media origin for staging — display uploaded media in admin UI
  origin {
    domain_name              = aws_s3_bucket.media.bucket_regional_domain_name
    origin_id                = "S3-9host-media-staging"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # Task 8.1: Media — /media/{tenant}/{site}/{filename} → 9host-media (staging)
  ordered_cache_behavior {
    path_pattern               = "/media/*"
    target_origin_id           = "S3-9host-media-staging"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.media.id # SEC-26

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.media_content.arn
    }

    min_ttl     = 0
    default_ttl = 86400
    max_ttl     = 31536000
  }

  default_cache_behavior {
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    target_origin_id           = "S3-9host-frontend-staging"
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.app_stage.id # SEC-26, JIN-135

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    # SPA routing: CF Function rewrites non-file paths to /index.html
    # (replaces custom_error_response so /media/* returns real S3 errors)
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_routing.arn
    }

    min_ttl     = 0
    default_ttl = 3600
    max_ttl     = 86400
  }

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.main.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  tags = {
    Name = "9host-frontend-staging"
  }
}

# S3 bucket policy: allow CloudFront OAC (staging) to read staging bucket.
# T-08: the sites distribution no longer serves the Admin SPA, so its grant is removed.
resource "aws_s3_bucket_policy" "frontend_staging" {
  bucket = aws_s3_bucket.frontend_staging.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowCloudFrontStaging"
        Effect = "Allow"
        Principal = {
          Service = "cloudfront.amazonaws.com"
        }
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.frontend_staging.arn}/*"
        Condition = {
          StringEquals = {
            "AWS:SourceArn" = aws_cloudfront_distribution.staging.arn
          }
        }
      }
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.frontend_staging]
}

# ------------------------------------------------------------------------------
# Production Admin SPA: app.echo9.net
# ------------------------------------------------------------------------------
resource "aws_cloudfront_distribution" "production" {
  provider = aws.us_east_1

  enabled             = true
  is_ipv6_enabled     = true
  comment             = "9host production frontend"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"
  wait_for_deployment = false

  aliases = flatten([for d in var.domains : ["app.${d}"]])

  origin {
    domain_name              = aws_s3_bucket.frontend_production.bucket_regional_domain_name
    origin_id                = "S3-9host-frontend-production"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # T-22: Media origin for production (mirrors staging, Task 8.1)
  origin {
    domain_name              = aws_s3_bucket.media.bucket_regional_domain_name
    origin_id                = "S3-9host-media-production"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # T-22: Media — /media/{tenant}/{site}/{filename} → 9host-media (production)
  ordered_cache_behavior {
    path_pattern               = "/media/*"
    target_origin_id           = "S3-9host-media-production"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.media.id # SEC-26

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.media_content.arn
    }

    min_ttl     = 0
    default_ttl = 86400
    max_ttl     = 31536000
  }

  default_cache_behavior {
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    target_origin_id           = "S3-9host-frontend-production"
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.app.id # SEC-26

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    # SPA routing: CF Function rewrites non-file paths to /index.html
    # (replaces custom_error_response so /media/* returns real S3 errors)
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_routing.arn
    }

    min_ttl     = 0
    default_ttl = 3600
    max_ttl     = 86400
  }

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.main.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  tags = {
    Name = "9host-frontend-production"
  }
}

resource "aws_s3_bucket_policy" "frontend_production" {
  bucket = aws_s3_bucket.frontend_production.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AllowCloudFrontProduction"
        Effect = "Allow"
        Principal = {
          Service = "cloudfront.amazonaws.com"
        }
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.frontend_production.arn}/*"
        Condition = {
          StringEquals = {
            "AWS:SourceArn" = aws_cloudfront_distribution.production.arn
          }
        }
      }
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.frontend_production]
}

# ------------------------------------------------------------------------------
# T-06: HostMappingKVS — hostname -> {"tenant","site_id"} (docs/SPEC.md §1B)
# Host keys are written by the 9host-api Lambda (api/site_storage.py) on publish
# and on custom-domain activation. "__preview_jwt_secret__" holds the draft
# preview HS256 key: sha256 of "<jwt secret>:9host-preview-v1" (one-way derived, so
# KVS readers cannot forge TUSER tokens; api/draft_handler.py signs with the same key).
# ------------------------------------------------------------------------------
resource "aws_cloudfront_key_value_store" "site_hosts" {
  name    = "9host-site-hosts-kvs"
  comment = "9host HostMappingKVS: hostname -> {tenant, site_id}; preview JWT secret"
}

resource "aws_cloudfrontkeyvaluestore_key" "preview_jwt_secret" {
  key_value_store_arn = aws_cloudfront_key_value_store.site_hosts.arn
  key                 = "__preview_jwt_secret__"
  value               = sha256("${random_password.jwt_signing.result}:9host-preview-v1")
}

# T-08: Landing page (US-02) — (www.)echo9.net -> landing site. Only when var.landing_site is set.
resource "aws_cloudfrontkeyvaluestore_key" "landing" {
  for_each = var.landing_site == null ? toset([]) : toset([var.landing_domain, "www.${var.landing_domain}"])

  key_value_store_arn = aws_cloudfront_key_value_store.site_hosts.arn
  key                 = each.value
  value               = jsonencode({ tenant = var.landing_site.tenant, site_id = var.landing_site.site_id })
}

# ------------------------------------------------------------------------------
# Task 1.97 / T-06: CloudFront Function — Host/X-Forwarded-Host → KVS → S3 path rewrite
# ------------------------------------------------------------------------------
resource "aws_cloudfront_function" "site_content" {
  name    = "9host-site-content"
  runtime = "cloudfront-js-2.0"
  comment = "Site content: Host via 9host-site-hosts-kvs (or /site/{tenant}/{site_id}/*) → S3"
  publish = true

  key_value_store_associations = [aws_cloudfront_key_value_store.site_hosts.arn]

  code = file("${path.module}/cf-site-content.js")
}

# ------------------------------------------------------------------------------
# Task 1.118: CloudFront Function — /preview?token=jwt → draft S3 path
# ------------------------------------------------------------------------------
resource "aws_cloudfront_function" "preview_content" {
  name    = "9host-preview-content"
  runtime = "cloudfront-js-2.0"
  comment = "Draft preview: /preview?token=jwt (HS256 verified via KVS secret) → S3 draft/ path"
  publish = true

  key_value_store_associations = [aws_cloudfront_key_value_store.site_hosts.arn]

  code = file("${path.module}/cf-preview-content.js")
}

# ------------------------------------------------------------------------------
# Task 1.110: CloudFront Function — /media/{tenant}/{site}/{filename} → S3
# ------------------------------------------------------------------------------
resource "aws_cloudfront_function" "media_content" {
  name    = "9host-media-content"
  runtime = "cloudfront-js-2.0"
  comment = "Media path rewrite: /media/{tenant}/{site}/{filename} → S3"
  publish = true

  code = file("${path.module}/cf-media-content.js")
}

# ------------------------------------------------------------------------------
# SPA routing for default behavior — replaces distribution-level custom_error_response
# so /site/* and /media/* behaviors can return real S3 errors instead of the SPA.
# ------------------------------------------------------------------------------
resource "aws_cloudfront_function" "spa_routing" {
  name    = "9host-spa-routing"
  runtime = "cloudfront-js-2.0"
  comment = "SPA routing: non-file paths → /index.html (admin frontend)"
  publish = true

  code = file("${path.module}/cf-spa-routing.js")
}

# ------------------------------------------------------------------------------
# Task 1.78 / T-08: Public Sites & Landing distribution (*.echo9.net, echo9.net, www)
# Default behavior serves published static HTML from 9host-sites via cf-site-content.js
# (Host / X-Forwarded-Host -> 9host-site-hosts-kvs -> /{tenant}/{site_id}/published/current/...).
# Host is NOT forwarded to S3 (forwarded_values has no headers); the viewer-request
# function sees every viewer header (incl. X-Forwarded-Host) without a cache-key change,
# and the cache key is the rewritten, per-site URI.
# ------------------------------------------------------------------------------
resource "aws_cloudfront_distribution" "sites" {
  provider = aws.us_east_1

  enabled             = true
  is_ipv6_enabled     = true
  comment             = "9host public sites + landing (*.echo9.net, echo9.net)"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"
  wait_for_deployment = false

  # Landing aliases are gated: echo9.net/www.echo9.net are currently attached to an
  # unmanaged distribution (E164B9WJ8ALT9F) — adding them before it releases them fails
  # the whole update with CNAMEAlreadyExists. Flip var.serve_landing_domain after cutover.
  aliases = concat(
    [for d in var.domains : "*.${d}"],
    var.serve_landing_domain ? [var.landing_domain, "www.${var.landing_domain}"] : []
  )

  # Task 1.97: 9host-sites origin for published site content
  origin {
    domain_name              = aws_s3_bucket.sites.bucket_regional_domain_name
    origin_id                = "S3-9host-sites"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # Task 1.110: 9host-media origin for tenant uploads
  origin {
    domain_name              = aws_s3_bucket.media.bucket_regional_domain_name
    origin_id                = "S3-9host-media"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend.id
  }

  # Task 1.110: Media — /media/{tenant}/{site}/{filename} → 9host-media.
  # SEC-12: site_content (not media_content) so the host must map to {tenant} (KVS).
  ordered_cache_behavior {
    path_pattern               = "/media/*"
    target_origin_id           = "S3-9host-media"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.media.id # SEC-26

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.site_content.arn
    }

    min_ttl     = 0
    default_ttl = 86400
    max_ttl     = 31536000
  }

  # Task 1.118: Draft preview — /preview*?token=jwt → 9host-sites draft/
  ordered_cache_behavior {
    path_pattern               = "/preview*"
    target_origin_id           = "S3-9host-sites"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.site_preview.id # SEC-26, JIN-135

    forwarded_values {
      query_string = true
      cookies {
        forward = "none"
      }
    }

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.preview_content.arn
    }

    min_ttl     = 0
    default_ttl = 0
    max_ttl     = 0
  }

  # Task 1.97: Legacy site content — /site/{tenant}/{site_id}/* → 9host-sites
  ordered_cache_behavior {
    path_pattern               = "/site/*"
    target_origin_id           = "S3-9host-sites"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.site.id # SEC-26

    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.site_content.arn
    }

    # JIN-483: S3 403/404 -> 404 with this site's published 404.html (infra/lambda-edge.tf).
    dynamic "lambda_function_association" {
      for_each = var.site_404_page ? [aws_lambda_function.site_404.qualified_arn] : []
      content {
        event_type   = "origin-response"
        lambda_arn   = lambda_function_association.value
        include_body = false
      }
    }

    min_ttl     = 0
    default_ttl = 60
    max_ttl     = 300
  }

  # T-08 (US-01/US-02): Host-routed published site — /* → 9host-sites published/current/
  default_cache_behavior {
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    target_origin_id           = "S3-9host-sites"
    compress                   = true
    viewer_protocol_policy     = "redirect-to-https"
    response_headers_policy_id = aws_cloudfront_response_headers_policy.site.id # SEC-26

    # No headers forwarded: Host stays the S3 origin host (required for OAC/S3).
    forwarded_values {
      query_string = false
      cookies {
        forward = "none"
      }
    }

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.site_content.arn
    }

    # JIN-483: S3 403/404 -> 404 with this site's published 404.html (infra/lambda-edge.tf).
    dynamic "lambda_function_association" {
      for_each = var.site_404_page ? [aws_lambda_function.site_404.qualified_arn] : []
      content {
        event_type   = "origin-response"
        lambda_arn   = lambda_function_association.value
        include_body = false
      }
    }

    # published/current/ is overwritten in place on publish — keep TTLs short.
    min_ttl     = 0
    default_ttl = 60
    max_ttl     = 300
  }

  # No custom_error_response (JIN-483): CloudFront does not run cf-site-content.js when it fetches a
  # custom error page, so a distribution error page could not be per site, and it would also cover
  # /media/*, which must keep returning real S3 errors. Missing site pages get their 404.html from
  # the 9host-site-404 origin-response function on the default and /site/* behaviours instead.

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.wildcard.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  tags = {
    Name = "9host-frontend-sites"
  }
}


# ------------------------------------------------------------------------------
# SEC-26: security response headers.
#   app_stage — admin SPA on stage.: HSTS, nosniff, no framing, referrer policy, CSP, X-Robots-Tag noindex (JIN-400).
#   app       — admin SPA on app. (prod): the same headers; its CSP lags app_stage by one phase.
#   site      — public sites (default, /site/*): nosniff + referrer policy + CSP. No HSTS: the same
#               responses reach tenant custom domains via Cloudflare, and a pinned HSTS would outlive them.
#   site_preview — /preview*: as site, but script-src allows the hashed draft-token script.
#   landing   — echo9.net, www.: nosniff + referrer policy + CSP.
#   landing_preview — the 9host-landing-preview distribution (T-33): landing's CSP + X-Robots-Tag noindex.
#   media     — /media/* uploads: nosniff + CSP sandbox, so an upload opened directly can't run script.
#
# JIN-135 / T-59 F-1: Content-Security-Policy, per the CSP rollout plan rev 3 (JIN-130).
# Each policy has its own mode: "off" (no CSP header), "report_only" (a
# Content-Security-Policy-Report-Only custom header) or "enforce" (security_headers_config).
# No report-uri / report-to (owner decision, JIN-126). infra/tests/csp-policy.test.mjs pins the
# directives; scripts/check_csp_headers.sh checks the live headers after a deploy.
# ------------------------------------------------------------------------------

locals {
  # Origins come from tofu references, never hard-coded hosts.
  csp_api      = aws_apigatewayv2_api.main.api_endpoint                          # https://<id>.execute-api.<region>.amazonaws.com
  csp_cognito  = "https://${split("/", aws_cognito_user_pool.main.endpoint)[0]}" # https://cognito-idp.<region>.amazonaws.com
  csp_media_s3 = "https://${aws_s3_bucket.media.bucket_domain_name} https://${aws_s3_bucket.media.bucket_regional_domain_name}"
  csp_embeds   = "https://www.youtube-nocookie.com https://player.vimeo.com https://www.google.com" # api/blocks/catalog.py, frontend/src/editor/blocks.tsx
  # Transitional hosts, only while a surface's bundle still loads them. Since PR-D no policy uses them;
  # infra/tests/csp-policy.test.mjs reads them to assert that no policy allows them.
  csp_gfonts_style = "https://fonts.googleapis.com" # until JIN-112 (PR #64) is live on that surface
  csp_gfonts_font  = "https://fonts.gstatic.com"
  csp_rsms         = "https://rsms.me" # until PR-0b (Puck no-external.css) is live on that surface

  # App directive template (plan §3.1), shared by app_stage and app. ORIGIN, EXTRA_STYLE_HOSTS and
  # EXTRA_FONT_HOSTS are filled from each policy's own inputs, so an edit to this text reaches BOTH
  # app policies in the same apply: treat it as a change to both surfaces.
  csp_app_template = [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' ORIGIN 'unsafe-inline' ${local.csp_api} EXTRA_STYLE_HOSTS",
    "font-src 'self' ORIGIN EXTRA_FONT_HOSTS",
    "img-src 'self' data: https:",
    "connect-src 'self' ${local.csp_api} ${local.csp_cognito} ${local.csp_media_s3}",
    "frame-src 'self' ${local.csp_embeds}",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ]

  # Per-policy app inputs (plan §2 condition): a mode or host change here reaches one surface only.
  csp_app_inputs = {
    app_stage = {
      mode              = "enforce" # PR-C: A1-A11 clean on stage in 3 engines, no rsms.me (JIN-135, JIN-142)
      origin            = "https://stage.${var.domains[0]}"
      extra_style_hosts = [] # PR-0b (#67) is live on stage, so no transitional hosts
      extra_font_hosts  = []
    }
    app = {
      mode              = "enforce" # PR-D: only after the develop->main release is live on app.echo9.net and A1-A11 re-ran clean there (JIN-145)
      origin            = "https://app.${var.domains[0]}"
      extra_style_hosts = [] # JIN-112 (self-hosted fonts) and PR-0b (#67) reach prod in that release
      extra_font_hosts  = []
    }
  }

  # Sites (plan §3.2, §3.3). SCRIPT_SRC is 'none' on live sites and the draft-token script hash on /preview*.
  csp_site_template = [
    "default-src 'self'",
    "script-src SCRIPT_SRC",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: https:",
    "font-src 'self'",
    "media-src 'self'",
    "frame-src ${local.csp_embeds}",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
  ]
  # base64(sha256(text between <script> and </script> in api/site_compiler.py _DRAFT_TOKEN_SCRIPT,
  # including the leading and trailing newline)). Pinned by api/tests/test_csp_pins.py.
  csp_preview_script_hash = "'sha256-Tes8tuCbHAdoo8BVSo8mXrCoxfHDKA6qAGeSAP/lqxE='"

  # Landing (plan §3.4).
  csp_landing_template = [
    "default-src 'self'",
    "script-src 'none'",
    "style-src 'self'",
    "font-src 'self'",
    "img-src 'self' data:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ]

  csp_policies = merge(
    { for name, p in local.csp_app_inputs : name => {
      mode = p.mode
      value = join("; ", [for d in local.csp_app_template : trimspace(replace(replace(replace(d,
        "ORIGIN", p.origin),
        "EXTRA_STYLE_HOSTS", join(" ", p.extra_style_hosts)),
      "EXTRA_FONT_HOSTS", join(" ", p.extra_font_hosts)))])
    } },
    # PR-B (JIN-141, plan §4 Phase 2): sites, /preview* and landing enforce the same values they
    # served as Report-Only after PR-A. Break-glass: docs/runbooks/csp-break-glass.md.
    {
      site = {
        mode  = "enforce"
        value = join("; ", [for d in local.csp_site_template : replace(d, "SCRIPT_SRC", "'none'")])
      }
      site_preview = {
        mode  = "enforce"
        value = join("; ", [for d in local.csp_site_template : replace(d, "SCRIPT_SRC", local.csp_preview_script_hash)])
      }
      landing = {
        mode  = "enforce"
        value = join("; ", local.csp_landing_template)
      }
    },
  )
}

resource "aws_cloudfront_response_headers_policy" "app_stage" {
  name = "9host-app-stage-security-headers"
  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = false
      override                   = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    dynamic "content_security_policy" {
      for_each = local.csp_policies["app_stage"].mode == "enforce" ? [local.csp_policies["app_stage"].value] : []
      content {
        content_security_policy = content_security_policy.value
        override                = true
      }
    }
  }
  # JIN-400: the admin SPA is never indexed. One custom_headers_config (the landing_preview shape):
  # the fixed X-Robots-Tag plus a dynamic item for the report-only CSP.
  custom_headers_config {
    items {
      header   = "X-Robots-Tag"
      value    = "noindex, nofollow"
      override = true
    }
    dynamic "items" {
      for_each = local.csp_policies["app_stage"].mode == "report_only" ? [local.csp_policies["app_stage"].value] : []
      content {
        header   = "Content-Security-Policy-Report-Only"
        value    = items.value
        override = true
      }
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "app" {
  name = "9host-app-security-headers"
  security_headers_config {
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = false
      override                   = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    dynamic "content_security_policy" {
      for_each = local.csp_policies["app"].mode == "enforce" ? [local.csp_policies["app"].value] : []
      content {
        content_security_policy = content_security_policy.value
        override                = true
      }
    }
  }
  # JIN-400: the admin SPA is never indexed. One custom_headers_config (the landing_preview shape):
  # the fixed X-Robots-Tag plus a dynamic item for the report-only CSP.
  custom_headers_config {
    items {
      header   = "X-Robots-Tag"
      value    = "noindex, nofollow"
      override = true
    }
    dynamic "items" {
      for_each = local.csp_policies["app"].mode == "report_only" ? [local.csp_policies["app"].value] : []
      content {
        header   = "Content-Security-Policy-Report-Only"
        value    = items.value
        override = true
      }
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "site" {
  name = "9host-site-security-headers"
  security_headers_config {
    content_type_options {
      override = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    dynamic "content_security_policy" {
      for_each = local.csp_policies["site"].mode == "enforce" ? [local.csp_policies["site"].value] : []
      content {
        content_security_policy = content_security_policy.value
        override                = true
      }
    }
  }
  dynamic "custom_headers_config" {
    for_each = local.csp_policies["site"].mode == "report_only" ? [local.csp_policies["site"].value] : []
    content {
      items {
        header   = "Content-Security-Policy-Report-Only"
        value    = custom_headers_config.value
        override = true
      }
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "site_preview" {
  name = "9host-site-preview-security-headers"
  security_headers_config {
    content_type_options {
      override = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    dynamic "content_security_policy" {
      for_each = local.csp_policies["site_preview"].mode == "enforce" ? [local.csp_policies["site_preview"].value] : []
      content {
        content_security_policy = content_security_policy.value
        override                = true
      }
    }
  }
  dynamic "custom_headers_config" {
    for_each = local.csp_policies["site_preview"].mode == "report_only" ? [local.csp_policies["site_preview"].value] : []
    content {
      items {
        header   = "Content-Security-Policy-Report-Only"
        value    = custom_headers_config.value
        override = true
      }
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "landing" {
  name = "9host-landing-security-headers"
  security_headers_config {
    content_type_options {
      override = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    dynamic "content_security_policy" {
      for_each = local.csp_policies["landing"].mode == "enforce" ? [local.csp_policies["landing"].value] : []
      content {
        content_security_policy = content_security_policy.value
        override                = true
      }
    }
  }
  dynamic "custom_headers_config" {
    for_each = local.csp_policies["landing"].mode == "report_only" ? [local.csp_policies["landing"].value] : []
    content {
      items {
        header   = "Content-Security-Policy-Report-Only"
        value    = custom_headers_config.value
        override = true
      }
    }
  }
}

# T-33 (JIN-227): preview.{domain} (develop's landing/). The same CSP value and mode as
# "landing" (read from local.csp_policies["landing"], never a copy), plus X-Robots-Tag so
# unreleased landing content is not indexed. Only aws_cloudfront_distribution.landing_preview uses it.
resource "aws_cloudfront_response_headers_policy" "landing_preview" {
  name = "9host-landing-preview-security-headers"
  security_headers_config {
    content_type_options {
      override = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
    dynamic "content_security_policy" {
      for_each = local.csp_policies["landing"].mode == "enforce" ? [local.csp_policies["landing"].value] : []
      content {
        content_security_policy = content_security_policy.value
        override                = true
      }
    }
  }
  # A policy has at most one custom_headers_config, so the report-only CSP is a dynamic item
  # next to the fixed X-Robots-Tag rather than a dynamic custom_headers_config block.
  custom_headers_config {
    items {
      header   = "X-Robots-Tag"
      value    = "noindex, nofollow"
      override = true
    }
    dynamic "items" {
      for_each = local.csp_policies["landing"].mode == "report_only" ? [local.csp_policies["landing"].value] : []
      content {
        header   = "Content-Security-Policy-Report-Only"
        value    = items.value
        override = true
      }
    }
  }
}

resource "aws_cloudfront_response_headers_policy" "media" {
  name = "9host-media-security-headers"
  security_headers_config {
    content_type_options {
      override = true
    }
    content_security_policy {
      content_security_policy = "sandbox; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"
      override                = true
    }
    referrer_policy {
      referrer_policy = "strict-origin-when-cross-origin"
      override        = true
    }
  }
}
