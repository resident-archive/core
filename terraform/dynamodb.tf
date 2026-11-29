# Existing tables, adopted as-is. prevent_destroy: they hold the whole archive.
resource "aws_dynamodb_table" "any_tracks" {
  name             = "any_tracks"
  billing_mode     = "PAY_PER_REQUEST"
  hash_key         = "host"
  range_key        = "id"
  stream_enabled   = true # was the trigger from from-residentadvisor (closed); can be turned off later
  stream_view_type = "NEW_AND_OLD_IMAGES"

  attribute {
    name = "host"
    type = "S"
  }
  attribute {
    name = "id"
    type = "N"
  }
  tags = local.table_tags
  lifecycle { prevent_destroy = true }
}

resource "aws_dynamodb_table" "any_duplicates" {
  name         = "any_duplicates"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "host"
  range_key    = "value"

  attribute {
    name = "host"
    type = "S"
  }
  attribute {
    name = "value"
    type = "S"
  }
  tags = local.table_tags
  lifecycle { prevent_destroy = true }
}

resource "aws_dynamodb_table" "ra_cursors" {
  name         = "ra_cursors"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "name"

  attribute {
    name = "name"
    type = "S"
  }
  tags = local.table_tags
  lifecycle { prevent_destroy = true }
}

resource "aws_dynamodb_table" "ra_playlists" {
  name         = "ra_playlists"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "year"
  range_key    = "num"

  attribute {
    name = "year"
    type = "N"
  }
  attribute {
    name = "num"
    type = "N"
  }
  tags = local.table_tags
  lifecycle { prevent_destroy = true }
}
