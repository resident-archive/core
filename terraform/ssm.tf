# One value per parameter under /homeplane/resident-archive/ (homeplane contract).
# SPOTIFY_DC and SPOTIFY_DC_EXPIRES are set by hand when the cookie is renewed.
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
