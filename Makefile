SYNC = functions/to-spotify

test:
	cd $(SYNC) && python -m pytest -q

# Search only, no writes. Needs AWS credentials and SPOTIFY_DC.
dry-run:
	cd $(SYNC) && DRY_RUN=1 RECHECK_DUPLICATES=1 MAX_ITEMS=$${MAX_ITEMS:-20} python -m ra_sync

.PHONY: test dry-run
