# One value per parameter under /homeplane/resident-archive/ (homeplane contract).
resource "aws_ssm_parameter" "aws_access_key_id" {
  name  = "/homeplane/resident-archive/AWS_ACCESS_KEY_ID"
  type  = "SecureString"
  value = aws_iam_access_key.homeplane.id
}

resource "aws_ssm_parameter" "aws_secret_access_key" {
  name  = "/homeplane/resident-archive/AWS_SECRET_ACCESS_KEY"
  type  = "SecureString"
  value = aws_iam_access_key.homeplane.secret
}

# Spotify app: its owner must have Premium (Spotify Development Mode rule,
# enforced since 9 Mar 2026) and the RA playlist user must be on its allowlist.
# Values are set out of band: aws ssm put-parameter --overwrite ...
resource "aws_ssm_parameter" "spotify" {
  for_each = toset(["SPOTIPY_CLIENT_ID", "SPOTIPY_CLIENT_SECRET", "SPOTIPY_USER"])
  name     = "/homeplane/resident-archive/${each.key}"
  type     = "SecureString"
  value    = "set-out-of-band"
  lifecycle { ignore_changes = [value] }
}
