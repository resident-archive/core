# Narrow identity for the homeplane CronJob: the 4 RA tables + the stats object.
data "aws_iam_policy_document" "to_spotify" {
  statement {
    actions = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem",
    "dynamodb:Query", "dynamodb:DescribeTable"]
    resources = [for t in local.tables :
    "arn:aws:dynamodb:eu-west-1:${data.aws_caller_identity.current.account_id}:table/${t}"]
  }
  statement {
    actions   = ["s3:PutObject"]
    resources = ["arn:aws:s3:::resident-archive/ra-stats.json"]
  }
}

resource "aws_iam_user" "homeplane" {
  name = "resident-archive-homeplane"
}

resource "aws_iam_user_policy" "homeplane" {
  name   = "to-spotify"
  user   = aws_iam_user.homeplane.name
  policy = data.aws_iam_policy_document.to_spotify.json
}

resource "aws_iam_access_key" "homeplane" {
  user = aws_iam_user.homeplane.name
}
