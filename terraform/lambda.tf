# Option (a). The function and its ECR repo exist; the old `4_min` rule was
# deleted on 22 Mar 2026. With run_on_lambda = false only the repo/function are
# adopted and nothing is scheduled.
resource "aws_ecr_repository" "to_spotify" {
  name                 = "ra_to-spotify"
  image_tag_mutability = "MUTABLE"
  image_scanning_configuration { scan_on_push = true }
}

variable "image_digest" {
  type        = string
  description = "Digest of the rebuilt image (make deploy-to-spotify)"
  default     = "sha256:6d7b769a4baf5125de8090c0d5fc40891db2227e8115d7af5ea5d2cd98a95c7e"
}

resource "aws_lambda_function" "to_spotify" {
  function_name = "residentify_to-spotify"
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.to_spotify.repository_url}@${var.image_digest}"
  role          = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/mirror-fm_lambda_function"
  memory_size   = 128
  timeout       = 303

  environment {
    variables = {
      RECHECK_DUPLICATES = "1"
      EXEC_SECONDS       = "280"
      # Spotify creds currently live here as plain env vars (set out of band).
    }
  }
  lifecycle { ignore_changes = [environment] }
}

resource "aws_cloudwatch_event_rule" "to_spotify" {
  count               = var.run_on_lambda ? 1 : 0
  name                = "resident-archive-to-spotify"
  schedule_expression = "rate(10 minutes)"
}

resource "aws_cloudwatch_event_target" "to_spotify" {
  count = var.run_on_lambda ? 1 : 0
  rule  = aws_cloudwatch_event_rule.to_spotify[0].name
  arn   = aws_lambda_function.to_spotify.arn
}

resource "aws_lambda_function_event_invoke_config" "to_spotify" {
  function_name          = aws_lambda_function.to_spotify.function_name
  maximum_retry_attempts = 0 # the 2 default async retries tripled the failing calls in Mar 2026
}

resource "aws_lambda_permission" "to_spotify" {
  count         = var.run_on_lambda ? 1 : 0
  statement_id  = "AllowEventBridgeSchedule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.to_spotify.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.to_spotify[0].arn
}
