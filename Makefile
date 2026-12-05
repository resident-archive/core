SYNC = functions/to-spotify

test:
	cd $(SYNC) && python -m pytest -q

# Search only, no writes. Needs AWS credentials and SPOTIFY_DC.
dry-run:
	cd $(SYNC) && DRY_RUN=1 RECHECK_DUPLICATES=1 MAX_ITEMS=$${MAX_ITEMS:-20} python -m ra_sync

YEAR_PAGES = utils/year-pages
SITE ?= ../resident-archive.github.io

# Static year recap pages into the site repo (reads DynamoDB). Review, then commit the site repo by hand.
# First time: cd utils/year-pages && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
year-pages:
	cd $(YEAR_PAGES) && .venv/bin/python -m recap --site $(abspath $(SITE))

.PHONY: test dry-run year-pages
