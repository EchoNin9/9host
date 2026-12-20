# ------------------------------------------------------------------------------
# ADR-0005 (JIN-127, T-59 F-8): per-client API rate limits at the edge.
#
#   viewer -> stage.{domain}/api/*  (CloudFront, WAFv2 web ACL)  -> 9host-api-edge (HTTP API) -> 9host-api Lambda
#
# 9host-api-edge is a second HTTP API on the same Lambda with its own throttle bucket. CloudFront is
# its only caller: its id is never published (no output, no CSP, no doc), the origin domain is
# wrapped in sensitive(), and the workflows mask/redact it in logs. The public 9host-api host keeps
# serving the not-yet-cut-over clients until step C disables it.
#
# CloudFront adds X-9host-Origin-Verify on the edge origin (it overwrites a viewer-sent copy); the
# Lambda checks it (api/origin_verify.py, API_ORIGIN_VERIFY = off | log | enforce).
# Rotation if the edge id leaks: bump var.api_edge_generation (docs/runbooks/api-waf-break-glass.md).
# ------------------------------------------------------------------------------

locals {
  # Derived like the preview key (cloudfront.tf): no new secret. api/origin_verify.py derives the
  # same value from the JWT signing key at runtime.
  api_origin_verify_value = sensitive(sha256("${random_password.jwt_signing.result}:9host-origin-v1"))
  api_edge_origin_domain  = sensitive(replace(aws_apigatewayv2_api.edge.api_endpoint, "https://", ""))
  api_edge_origin_id      = "APIGW-9host-api-edge"

  # AWS managed CloudFront policies, hard-coded so the deploy role needs no extra read action.
  cf_cache_policy_caching_disabled               = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
  cf_origin_request_policy_all_viewer_except_host = "b689b0a8-53d0-40ab-baf2-68738e2966ac"

  # Anonymous API routes (api/handler.py). Rule anon-routes limits these per IP even when a junk
  # Authorization header is sent, since they ignore it.
  api_anon_prefixes = ["/api/auth/", "/api/templates/", "/api/health", "/api/webhooks/"]
}

# ------------------------------------------------------------------------------
# Edge HTTP API (CloudFront-only origin)
# ------------------------------------------------------------------------------

resource "terraform_data" "api_edge_generation" {
  input = var.api_edge_generation
}

resource "aws_apigatewayv2_api" "edge" {
  name          = "9host-api-edge"
  protocol_type = "HTTP"
  description   = "9host API behind CloudFront + WAF (ADR-0005). Do not publish this API's id."

  # No cors_configuration: callers are same-origin through CloudFront.

  lifecycle {
    replace_triggered_by = [terraform_data.api_edge_generation]
  }

  tags = {
    Name = "9host-api-edge"
  }
}

resource "aws_apigatewayv2_integration" "edge_lambda" {
  api_id                 = aws_apigatewayv2_api.edge.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "edge_default" {
  api_id    = aws_apigatewayv2_api.edge.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.edge_lambda.id}"
}

resource "aws_apigatewayv2_stage" "edge_default" {
  api_id      = aws_apigatewayv2_api.edge.id
  name        = "$default"
  auto_deploy = true

  # Its own bucket (same numbers as SEC-06): a flood on the public 9host-api host no longer drains it.
  default_route_settings {
    throttling_burst_limit = 200
    throttling_rate_limit  = 100
  }
}

resource "aws_lambda_permission" "api_gateway_edge" {
  statement_id  = "AllowAPIGatewayEdgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.edge.execution_arn}/*/*"
}

# ------------------------------------------------------------------------------
# /api/* response headers (review M5): API responses now share the SPA's origin.
# Kept here, apart from the CSP locals in cloudfront.tf.
# ------------------------------------------------------------------------------

resource "aws_cloudfront_response_headers_policy" "api_edge" {
  name    = "9host-api-edge"
  comment = "9host /api/* security headers (ADR-0005)"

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
      referrer_policy = "no-referrer"
      override        = true
    }
    content_security_policy {
      content_security_policy = "default-src 'none'; frame-ancestors 'none'"
      override                = true
    }
  }
}

# ------------------------------------------------------------------------------
# WAFv2: one web ACL per protected app distribution (review M2). Every rule is scoped to /api/*
# and keyed on the viewer IP; var.api_edge_waf_mode sets count (soak) or block per environment.
# ------------------------------------------------------------------------------

resource "aws_wafv2_web_acl" "api_edge" {
  for_each = var.api_edge_waf_mode
  provider = aws.us_east_1

  name        = "9host-api-edge-${each.key}"
  description = "9host per-IP API rate limits, ${each.key} (ADR-0005)"
  scope       = "CLOUDFRONT"

  default_action {
    allow {}
  }

  custom_response_body {
    key          = "too_many_requests"
    content_type = "APPLICATION_JSON"
    content      = jsonencode({ error = "Too many requests. Try again in a few minutes." })
  }

  # 0: site login. Prefix match after URL_DECODE + LOWERCASE, so "/api/auth/site-login/" or an
  # encoded path can't escape it (review M1).
  rule {
    name     = "anon-site-login"
    priority = 0

    action {
      dynamic "count" {
        for_each = each.value == "count" ? [1] : []
        content {}
      }
      dynamic "block" {
        for_each = each.value == "block" ? [1] : []
        content {
          custom_response {
            response_code            = 429
            custom_response_body_key = "too_many_requests"
            response_header {
              name  = "Retry-After"
              value = "300"
            }
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = 20
        evaluation_window_sec = 300
        aggregate_key_type    = "IP"

        scope_down_statement {
          byte_match_statement {
            search_string         = "/api/auth/site-login"
            positional_constraint = "STARTS_WITH"
            field_to_match {
              uri_path {}
            }
            text_transformation {
              priority = 0
              type     = "URL_DECODE"
            }
            text_transformation {
              priority = 1
              type     = "LOWERCASE"
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "9host-api-edge-${each.key}-anon-site-login"
      sampled_requests_enabled   = true
    }
  }

  # 1: /api/* without an Authorization header. (WAF allows only three nested and/or/not levels under
  # a scope-down, so "no header OR anonymous prefix" is split into rules 1 and 2, each with its own
  # 300 counter.)
  rule {
    name     = "anon-no-auth"
    priority = 1

    action {
      dynamic "count" {
        for_each = each.value == "count" ? [1] : []
        content {}
      }
      dynamic "block" {
        for_each = each.value == "block" ? [1] : []
        content {
          custom_response {
            response_code            = 429
            custom_response_body_key = "too_many_requests"
            response_header {
              name  = "Retry-After"
              value = "300"
            }
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = 300
        evaluation_window_sec = 300
        aggregate_key_type    = "IP"

        scope_down_statement {
          and_statement {
            statement {
              byte_match_statement {
                search_string         = "/api/"
                positional_constraint = "STARTS_WITH"
                field_to_match {
                  uri_path {}
                }
                text_transformation {
                  priority = 0
                  type     = "NONE"
                }
              }
            }
            statement {
              not_statement {
                statement {
                  size_constraint_statement {
                    comparison_operator = "GT"
                    size                = 0
                    field_to_match {
                      single_header {
                        name = "authorization"
                      }
                    }
                    text_transformation {
                      priority = 0
                      type     = "NONE"
                    }
                  }
                }
              }
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "9host-api-edge-${each.key}-anon-no-auth"
      sampled_requests_enabled   = true
    }
  }

  # 2: anonymous route prefixes whatever headers they carry, so a junk Authorization header can't
  # escape the anonymous limit (review M1). URL_DECODE + LOWERCASE as in rule 0.
  rule {
    name     = "anon-routes"
    priority = 2

    action {
      dynamic "count" {
        for_each = each.value == "count" ? [1] : []
        content {}
      }
      dynamic "block" {
        for_each = each.value == "block" ? [1] : []
        content {
          custom_response {
            response_code            = 429
            custom_response_body_key = "too_many_requests"
            response_header {
              name  = "Retry-After"
              value = "300"
            }
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = 300
        evaluation_window_sec = 300
        aggregate_key_type    = "IP"

        scope_down_statement {
          or_statement {
            dynamic "statement" {
              for_each = local.api_anon_prefixes
              content {
                byte_match_statement {
                  search_string         = statement.value
                  positional_constraint = "STARTS_WITH"
                  field_to_match {
                    uri_path {}
                  }
                  text_transformation {
                    priority = 0
                    type     = "URL_DECODE"
                  }
                  text_transformation {
                    priority = 1
                    type     = "LOWERCASE"
                  }
                }
              }
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "9host-api-edge-${each.key}-anon-routes"
      sampled_requests_enabled   = true
    }
  }

  # 3: every /api/* request, authenticated included.
  rule {
    name     = "api-per-ip"
    priority = 3

    action {
      dynamic "count" {
        for_each = each.value == "count" ? [1] : []
        content {}
      }
      dynamic "block" {
        for_each = each.value == "block" ? [1] : []
        content {
          custom_response {
            response_code            = 429
            custom_response_body_key = "too_many_requests"
            response_header {
              name  = "Retry-After"
              value = "300"
            }
          }
        }
      }
    }

    statement {
      rate_based_statement {
        limit                 = 3000
        evaluation_window_sec = 300
        aggregate_key_type    = "IP"

        scope_down_statement {
          byte_match_statement {
            search_string         = "/api/"
            positional_constraint = "STARTS_WITH"
            field_to_match {
              uri_path {}
            }
            text_transformation {
              priority = 0
              type     = "NONE"
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "9host-api-edge-${each.key}-api-per-ip"
      sampled_requests_enabled   = true
    }
  }

  # 4: AWS managed IP reputation list (no subscription fee), /api/* only.
  rule {
    name     = "aws-ip-reputation"
    priority = 4

    override_action {
      dynamic "count" {
        for_each = each.value == "count" ? [1] : []
        content {}
      }
      dynamic "none" {
        for_each = each.value == "block" ? [1] : []
        content {}
      }
    }

    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesAmazonIpReputationList"

        scope_down_statement {
          byte_match_statement {
            search_string         = "/api/"
            positional_constraint = "STARTS_WITH"
            field_to_match {
              uri_path {}
            }
            text_transformation {
              priority = 0
              type     = "NONE"
            }
          }
        }
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "9host-api-edge-${each.key}-ip-reputation"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "9host-api-edge-${each.key}"
    sampled_requests_enabled   = true
  }

  tags = {
    Name = "9host-api-edge-${each.key}"
  }
}

# ------------------------------------------------------------------------------
# WAF logs (review M6): only COUNT/BLOCK matches, Authorization and Cookie redacted, 90 days
# like the API logs (logs.tf). WAF requires the "aws-waf-logs-" name prefix.
# ------------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "api_waf" {
  for_each = var.api_edge_waf_mode
  provider = aws.us_east_1

  name              = "aws-waf-logs-9host-api-edge-${each.key}"
  retention_in_days = 90
}

resource "aws_wafv2_web_acl_logging_configuration" "api_edge" {
  for_each = var.api_edge_waf_mode
  provider = aws.us_east_1

  resource_arn            = aws_wafv2_web_acl.api_edge[each.key].arn
  log_destination_configs = [aws_cloudwatch_log_group.api_waf[each.key].arn]

  redacted_fields {
    single_header {
      name = "authorization"
    }
  }
  redacted_fields {
    single_header {
      name = "cookie"
    }
  }

  logging_filter {
    default_behavior = "DROP"

    filter {
      behavior    = "KEEP"
      requirement = "MEETS_ANY"
      condition {
        action_condition {
          action = "COUNT"
        }
      }
      condition {
        action_condition {
          action = "BLOCK"
        }
      }
    }
  }
}
