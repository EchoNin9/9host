data "aws_caller_identity" "current" {}

# ------------------------------------------------------------------------------
# GitHub OIDC provider (for Actions to assume IAM roles without long-lived keys)
# One per AWS account. If you already have one (e.g. from another project), import it:
#   tofu import aws_iam_openid_connect_provider.github arn:aws:iam::ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com
# ------------------------------------------------------------------------------
data "tls_certificate" "github" {
  url = "https://token.actions.githubusercontent.com"
}

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = [data.tls_certificate.github.certificates[0].sha1_fingerprint]
}

# ------------------------------------------------------------------------------
# IAM role: GitHub Actions – Staging (develop branch)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "github_staging_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_org_repo}:ref:refs/heads/develop"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "github_staging" {
  name               = "9host-github-actions-staging"
  assume_role_policy = data.aws_iam_policy_document.github_staging_assume.json
}

# ------------------------------------------------------------------------------
# IAM role: GitHub Actions – Production (main branch)
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "github_production_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringLike"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_org_repo}:ref:refs/heads/main"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "github_production" {
  name               = "9host-github-actions-production"
  assume_role_policy = data.aws_iam_policy_document.github_production_assume.json
}

# ------------------------------------------------------------------------------
# Policy: Phase 1 deploy (ACM, Route 53). Expand as you add S3, Lambda, etc.
# ------------------------------------------------------------------------------
data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "ACM"
    effect    = "Allow"
    actions   = ["acm:*"]
    resources = ["*"]
  }

  # Route 53 omitted — DNS hosted on CloudNS

  statement {
    sid       = "STS"
    effect    = "Allow"
    actions   = ["sts:GetCallerIdentity"]
    resources = ["*"]
  }

  # Allow deploy role to update the deploy policy (self-update for IAM permission changes).
  # GetPolicy / GetPolicyVersion come from IAMRead (policy/9host-*). JIN-315: this policy is near
  # IAM's 6144-character limit (whitespace excluded); keep additions short and avoid duplicates.
  statement {
    sid    = "IAMDeployPolicy"
    effect = "Allow"
    actions = [
      "iam:ListPolicyVersions",
      "iam:CreatePolicyVersion",
      "iam:DeletePolicyVersion"
    ]
    resources = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/9host-deploy"]
  }

  statement {
    sid       = "DynamoDB"
    effect    = "Allow"
    actions   = ["dynamodb:*"]
    resources = ["arn:aws:dynamodb:*:*:table/9host-*"]
  }

  statement {
    sid    = "IAMRead"
    effect = "Allow"
    actions = [
      "iam:GetOpenIDConnectProvider",
      "iam:GetPolicy",
      "iam:GetPolicyVersion",
      "iam:GetRole",
      "iam:GetRolePolicy",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies"
    ]
    resources = [
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:oidc-provider/token.actions.githubusercontent.com",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/9host-*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/9host-*"
    ]
  }

  # Create/update IAM roles (e.g. 9host-api-lambda) — CI needs CreateRole, TagRole, AttachRolePolicy, PassRole,
  # and PutRolePolicy / DeleteRolePolicy for inline role policies (was the IAMRolePolicy statement, same resource)
  statement {
    sid    = "IAMRole"
    effect = "Allow"
    actions = [
      "iam:CreateRole",
      "iam:DeleteRole",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
      "iam:PassRole",
      "iam:ListInstanceProfilesForRole",
      "iam:PutRolePolicy",
      "iam:DeleteRolePolicy"
    ]
    resources = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/9host-*"]
  }

  statement {
    sid    = "S3State"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:ListBucket"
    ]
    resources = [
      "arn:aws:s3:::9host-tofu-state-*",
      "arn:aws:s3:::9host-tofu-state-*/*"
    ]
  }

  statement {
    sid    = "DynamoDBStateLock"
    effect = "Allow"
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:DeleteItem",
      "dynamodb:ConditionCheckItem",
      "dynamodb:BatchGetItem"
    ]
    resources = ["arn:aws:dynamodb:*:*:table/9host-tofu-state-lock"]
  }

  statement {
    sid    = "S3Frontend"
    effect = "Allow"
    actions = [
      "s3:CreateBucket",
      "s3:DeleteBucket",
      "s3:GetBucketAcl",
      "s3:GetAccelerateConfiguration",
      "s3:GetBucketOwnershipControls",
      "s3:GetBucketPolicy",
      "s3:GetBucketPublicAccessBlock",
      "s3:GetBucketVersioning",
      "s3:GetBucketCors",
      "s3:GetBucketWebsite",
      "s3:GetBucketRequestPayment",
      "s3:GetBucketTagging",
      "s3:GetBucketLocation",
      "s3:GetBucketLogging",
      "s3:GetLifecycleConfiguration",
      "s3:PutLifecycleConfiguration",
      "s3:GetReplicationConfiguration",
      "s3:GetBucketObjectLockConfiguration",
      "s3:GetEncryptionConfiguration",
      "s3:PutBucketOwnershipControls",
      "s3:PutBucketPolicy",
      "s3:PutBucketPublicAccessBlock",
      "s3:PutBucketTagging",
      "s3:PutBucketVersioning",
      "s3:PutBucketCors",
      "s3:PutObject",
      "s3:DeleteObject",
      "s3:ListBucket",
      "s3:GetObject"
    ]
    resources = [
      "arn:aws:s3:::9host-frontend-staging",
      "arn:aws:s3:::9host-frontend-staging/*",
      "arn:aws:s3:::9host-frontend-production",
      "arn:aws:s3:::9host-frontend-production/*",
      "arn:aws:s3:::9host-sites",
      "arn:aws:s3:::9host-sites/*",
      "arn:aws:s3:::9host-media",
      "arn:aws:s3:::9host-media/*",
      "arn:aws:s3:::9host-landing*"
    ]
  }

  statement {
    sid    = "Cognito"
    effect = "Allow"
    actions = [
      "cognito-idp:CreateUserPool",
      "cognito-idp:UpdateUserPool",
      "cognito-idp:DeleteUserPool",
      "cognito-idp:DescribeUserPool",
      "cognito-idp:GetUserPoolMfaConfig",
      "cognito-idp:SetUserPoolMfaConfig",
      "cognito-idp:CreateUserPoolClient",
      "cognito-idp:UpdateUserPoolClient",
      "cognito-idp:DeleteUserPoolClient",
      "cognito-idp:DescribeUserPoolClient",
      "cognito-idp:CreateUserPoolDomain",
      "cognito-idp:UpdateUserPoolDomain",
      "cognito-idp:DeleteUserPoolDomain",
      "cognito-idp:DescribeUserPoolDomain",
      "cognito-idp:CreateGroup",
      "cognito-idp:UpdateGroup",
      "cognito-idp:DeleteGroup",
      "cognito-idp:GetGroup",
      "cognito-idp:ListGroups",
      "cognito-idp:TagResource",
      "cognito-idp:UntagResource",
      "cognito-idp:ListTagsForResource"
    ]
    resources = ["*"]
  }

  # JIN-315: aws_cloudwatch_log_group.api_lambda (import, read, 90-day retention)
  statement {
    sid    = "LambdaLogs"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:DeleteLogGroup",
      "logs:PutRetentionPolicy",
      "logs:DeleteRetentionPolicy",
      "logs:ListTagsForResource"
    ]
    resources = ["arn:aws:logs:*:*:log-group:/aws/lambda/9host-*"]
  }

  # Lambda: deploy + read for OpenTofu state refresh (GetFunction, GetPolicy, etc.)
  # JIN-483: the wildcards replace the explicit lists (GetFunction + GetFunctionCodeSigningConfig +
  # GetFunctionConfiguration, UpdateFunctionCode/Configuration, Add/RemovePermission, Tag/Untag/
  # ListTags) to make room under the 6144-char limit for the Lambda@Edge actions: PublishVersion
  # (publish = true) and Enable/DisableReplication* (associate / disassociate 9host-site-404 with
  # CloudFront; AWS requires the trailing *). Still scoped to 9host-* functions. No
  # iam:CreateServiceLinkedRole: the Lambda replicator and CloudFront logger roles already exist.
  statement {
    sid    = "Lambda"
    effect = "Allow"
    actions = [
      "lambda:CreateFunction",
      "lambda:DeleteFunction",
      "lambda:GetFunction*",
      "lambda:GetPolicy",
      "lambda:ListVersionsByFunction",
      "lambda:UpdateFunction*",
      "lambda:*Permission",
      "lambda:*Tag*",
      "lambda:PublishVersion",
      "lambda:EnableReplication*",
      "lambda:DisableReplication*"
    ]
    resources = ["arn:aws:lambda:*:*:function:9host-*"]
  }

  statement {
    sid    = "APIGateway"
    effect = "Allow"
    actions = [
      "apigateway:GET",
      "apigateway:POST",
      "apigateway:PUT",
      "apigateway:PATCH",
      "apigateway:DELETE"
    ]
    resources = ["arn:aws:apigateway:*::/apis/*", "arn:aws:apigateway:*::/apis/*/*"]
  }

  statement {
    sid    = "SecretsManager"
    effect = "Allow"
    actions = [
      "secretsmanager:CreateSecret",
      "secretsmanager:DeleteSecret",
      "secretsmanager:DescribeSecret",
      "secretsmanager:GetSecretValue",
      "secretsmanager:GetResourcePolicy",
      "secretsmanager:PutSecretValue",
      "secretsmanager:TagResource"
    ]
    resources = ["arn:aws:secretsmanager:*:*:secret:9host-*"]
  }

  statement {
    sid    = "EventBridge"
    effect = "Allow"
    actions = [
      "events:PutRule",
      "events:PutTargets",
      "events:DeleteRule",
      "events:RemoveTargets",
      "events:DescribeRule",
      "events:ListTargetsByRule",
      "events:ListTagsForResource"
    ]
    resources = ["arn:aws:events:*:*:rule/9host-*"]
  }

  statement {
    sid    = "CloudFront"
    effect = "Allow"
    actions = [
      "cloudfront:CreateDistribution",
      "cloudfront:UpdateDistribution",
      "cloudfront:GetDistribution",
      "cloudfront:GetDistributionConfig",
      "cloudfront:DeleteDistribution",
      "cloudfront:TagResource",
      "cloudfront:ListTagsForResource",
      "cloudfront:ListDistributions",
      "cloudfront:CreateOriginAccessControl",
      "cloudfront:GetOriginAccessControl",
      "cloudfront:UpdateOriginAccessControl",
      "cloudfront:DeleteOriginAccessControl",
      "cloudfront:ListOriginAccessControls",
      "cloudfront:CreateInvalidation",
      "cloudfront:CreateFunction",
      "cloudfront:UpdateFunction",
      "cloudfront:GetFunction",
      "cloudfront:DeleteFunction",
      "cloudfront:PublishFunction",
      "cloudfront:DescribeFunction",
      "cloudfront:ListFunctions",
      "cloudfront:TestFunction", # T-21: CI smoke-tests the DEVELOPMENT stage before publishing
      "cloudfront:*ResponseHeadersPolic*" # SEC-26: security headers policies
    ]
    resources = ["*"]
  }

  # T-06: 9host-site-hosts-kvs (CloudFront KeyValueStore) + its __preview_jwt_secret__ key
  # T-16: wildcards keep 9host-deploy under IAM's 6144-char managed-policy limit.
  # Management actions stay on "*" (create/list cannot be scoped to a not-yet-known KVS ARN).
  statement {
    sid       = "CloudFrontKeyValueStore"
    effect    = "Allow"
    actions   = ["cloudfront:*KeyValueStore*"]
    resources = ["*"]
  }

  # T-16: data-plane key access scoped to the 9host KVS only
  statement {
    sid       = "CloudFrontKeyValueStoreKeys"
    effect    = "Allow"
    actions   = ["cloudfront-keyvaluestore:*"]
    resources = [aws_cloudfront_key_value_store.site_hosts.arn]
  }

  # JIN-315: DescribeLogGroups is authorised on an account-level ARN, not the group's, so it cannot
  # be scoped to /aws/lambda/9host-*. Read-only metadata (names, retention, sizes). Kept last so
  # adding it does not reorder the statements above in the plan diff.
  statement {
    sid       = "LogsDescribe"
    effect    = "Allow"
    actions   = ["logs:DescribeLogGroups"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "deploy" {
  name   = "9host-deploy"
  policy = data.aws_iam_policy_document.deploy.json
}

resource "aws_iam_role_policy_attachment" "github_staging_deploy" {
  role       = aws_iam_role.github_staging.name
  policy_arn = aws_iam_policy.deploy.arn
}

resource "aws_iam_role_policy_attachment" "github_production_deploy" {
  role       = aws_iam_role.github_production.name
  policy_arn = aws_iam_policy.deploy.arn
}
