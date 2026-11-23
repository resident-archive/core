import {
  to = aws_dynamodb_table.any_tracks
  id = "any_tracks"
}
import {
  to = aws_dynamodb_table.any_duplicates
  id = "any_duplicates"
}
import {
  to = aws_dynamodb_table.ra_cursors
  id = "ra_cursors"
}
import {
  to = aws_dynamodb_table.ra_playlists
  id = "ra_playlists"
}
import {
  to = aws_ecr_repository.to_spotify
  id = "ra_to-spotify"
}
import {
  to = aws_lambda_function.to_spotify
  id = "residentify_to-spotify"
}
