# ------------------------------------------------------------------------------
# JIN-483: SitePageNotFound — Lambda@Edge origin-response on the sites distribution.
# A missing path on a tenant site returns HTTP 404 with that site's published 404.html
# instead of S3's 403 AccessDenied XML. Code: infra/lambda-edge/site-404.mjs.
# Tests: infra/tests/site-404-edge.test.mjs.
# JIN-480: memory_size 512 and the S3 SDK loaded at init (not per request) fix a ~4 s cold start
# that served the plain-text fallback and ran close to the 5 s timeout.
#
# Lambda@Edge rules: the function lives in us-east-1, is associated by numbered version
# (publish = true), its role is assumable by edgelambda.amazonaws.com, and it has no
# environment variables (the bucket comes from config.json in the zip).
#
# Rollback: set var.site_404_page = false. That drops the CloudFront associations and leaves the
# function in place; a replicated Lambda@Edge function can only be deleted some hours after the
# last association is removed, so delete these resources in a later change if ever needed.
# ------------------------------------------------------------------------------

data "archive_file" "site_404" {
  type        = "zip"
  output_path = "${path.module}/.build/site_404_edge.zip"

  source {
    content  = file("${path.module}/lambda-edge/site-404.mjs")
    filename = "index.mjs"
  }

  source {
    content  = jsonencode({ bucket = aws_s3_bucket.sites.bucket, region = var.aws_region })
    filename = "config.json"
  }
}

resource "aws_iam_role" "site_404_edge" {
  name = "9host-site-404-edge"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Principal = {
          Service = ["lambda.amazonaws.com", "edgelambda.amazonaws.com"]
        }
        Action = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy" "site_404_edge" {
  name = "9host-site-404-edge"
  role = aws_iam_role.site_404_edge.id

  # Deliberately NO CloudWatch Logs permissions. Without logs:CreateLogGroup / CreateLogStream /
  # PutLogEvents, Lambda cannot write this function's per-invocation records
  # (/aws/lambda/us-east-1.9host-site-404 in each edge region), so hosted-site visits are not
  # logged anywhere new. landing/privacy.html says hosted-site visits aren't logged and application
  # logs are kept about 90 days; AGENTS.md "Privacy and terms" requires an owner-approved privacy
  # update before any logging change. Adding logs here later needs that update first, plus
  # managed log groups with a retention that matches the notice.
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Only each site's published 404 page: never draft/, published/v{N}/ or other pages.
        Sid      = "ReadPublished404"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.sites.arn}/*/published/current/404.html"
      }
    ]
  })
}

resource "aws_lambda_function" "site_404" {
  provider = aws.us_east_1

  function_name = "9host-site-404"
  description   = "JIN-483: tenant-site 404 page (origin-response on the sites distribution)"
  role          = aws_iam_role.site_404_edge.arn
  handler       = "index.handler"
  runtime       = "nodejs22.x"
  publish       = true

  filename         = data.archive_file.site_404.output_path
  source_code_hash = data.archive_file.site_404.output_base64sha256

  # JIN-480: 512 MB (was 128) for CPU: the cold first read of a 404 page took ~4 s at 128 MB.
  memory_size = 512
  timeout     = 5

  tags = {
    Name = "9host-site-404"
  }
}
