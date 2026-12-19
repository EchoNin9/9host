# ------------------------------------------------------------------------------
# JIN-315: CloudWatch log retention. The API logs (request lines, audit lines such as
# admin_user_deleted with its snapshot) are kept 90 days, as the privacy policy states.
# Lambda created the group on first invoke, so it is imported rather than created.
# It is the only 9host log group (checked 19 Dec 2026).
# ------------------------------------------------------------------------------

import {
  to = aws_cloudwatch_log_group.api_lambda
  id = "/aws/lambda/9host-api"
}

resource "aws_cloudwatch_log_group" "api_lambda" {
  name              = "/aws/lambda/9host-api"
  retention_in_days = 90
}
