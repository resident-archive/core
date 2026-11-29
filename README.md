# Resident Archive

https://residentarchive.com / [@residentarchive](https://twitter.com/ResidentArchive)

Resident Archive keeps the entire [RA](https://ra.co) music collection in sync with Spotify:

## Features

Automatically builds yearly playlists from:

   - up to 1 million existing RA songs,
      - https://ra.co/tracks/1
      - https://ra.co/tracks/1000000
      - ...
   - daily new RA songs ([discontinued](https://twitter.com/ResidentArchive/status/1349521888607936512))
   - previously unreleased RA songs that were released on Spotify today.

## How it works

RA closed its track pages, so the archive (~862k tracks in DynamoDB) no longer
grows. What still runs is [`to-spotify`](functions/to-spotify/): a CronJob on
homeplane (k3s) that searches archived tracks on Spotify and adds new matches
to the yearly playlists. State stays in DynamoDB (`terraform/`).

Retired (kept for reference): [`from-residentadvisor`](functions/from-residentadvisor/),
[`to-twitter`](functions/to-twitter/).

