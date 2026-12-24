# ------------------------------------------------------------------------------
# JIN-483: SitePageNotFound — Lambda@Edge origin-response on the sites distribution.
# A missing path on a tenant site returns HTTP 404 with that site's published 404.html
# instead of S3's 403 AccessDenied XML. Code: infra/lambda-edge/site-404.mjs.
# Tests: infra/tests/site-404-edge.test.mjs.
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

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Only each site's published 404 page: never draft/, published/v{N}/ or other pages.
        Sid      = "ReadPublished404"
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "${aws_s3_bucket.sites.arn}/*/published/current/404.html"
      },
      {
        # Lambda@Edge writes to /aws/lambda/us-east-1.<name> in the region that ran it.
        Sid      = "Logs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:*:${data.aws_caller_identity.current.account_id}:log-group:/aws/lambda/us-east-1.9host-site-404*"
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

  memory_size = 128
  timeout     = 5

  tags = {
    Name = "9host-site-404"
  }
}
