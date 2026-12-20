# ------------------------------------------------------------------------------
# API Gateway HTTP API (9host-api) — Task 1.10
# $default route -> Lambda proxy integration. Uses tenant middleware.
# ------------------------------------------------------------------------------

resource "aws_apigatewayv2_api" "main" {
  name          = "9host-api"
  protocol_type = "HTTP"
  description   = "9host API — tenant-scoped handlers"

  cors_configuration {
    allow_origins = ["*"]
    allow_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    allow_headers = ["*"]
    max_age       = 300
  }

  tags = {
    Name = "9host-api"
  }
}

resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.main.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api.invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "default" {
  api_id    = aws_apigatewayv2_api.main.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

# ADR-0005 (JIN-127, T-59 F-8): the anonymous routes get their own route keys, so each has its own
# throttle bucket. A flood on one of them is throttled there, and the $default route that carries
# the authenticated admin/editor traffic keeps its own 100/200. Same Lambda integration; the handler
# routes on rawPath, so nothing changes for it. Per-client (per-IP) limits were rejected on cost
# (no WAF, owner, 20 Dec 2026). A trailing-slash or other variant of these paths still lands on
# $default (residual, see ADR-0005).
locals {
  api_anon_route_throttles = {
    "POST /api/auth/site-login"   = { rate = 5, burst = 10 }  # TUSER login; per-account lockout too (SEC-31)
    "GET /api/templates/{proxy+}" = { rate = 10, burst = 50 } # template CSS; the gallery loads ~19 at once
    "GET /api/health"             = { rate = 1, burst = 5 }   # no monitor is configured
    "POST /api/webhooks/stripe"   = { rate = 5, burst = 20 }  # Stripe retries; billing is off
  }
}

resource "aws_apigatewayv2_route" "anon" {
  for_each = local.api_anon_route_throttles

  api_id    = aws_apigatewayv2_api.main.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.main.id
  name        = "$default"
  auto_deploy = true

  # SEC-06: cap request rate (was only the account-wide default). App-level lockout lives in
  # site_auth_handler; this bounds brute-force and cost amplification across all routes.
  default_route_settings {
    throttling_burst_limit = 200
    throttling_rate_limit  = 100
  }

  # ADR-0005: lower, separate limits for the anonymous routes (see locals above).
  dynamic "route_settings" {
    for_each = local.api_anon_route_throttles
    content {
      route_key              = route_settings.key
      throttling_rate_limit  = route_settings.value.rate
      throttling_burst_limit = route_settings.value.burst
    }
  }

  depends_on = [aws_apigatewayv2_route.anon]
}

resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.main.execution_arn}/*/*"
}
