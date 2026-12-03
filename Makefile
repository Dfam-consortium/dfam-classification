PYTHON ?= python3
COUNTS ?= stats/dfam-4.0-family-counts.tsv
VERSION := $(shell cat VERSION)
# The newest release kept in releases/, other than the version being
# prepared. Its paths.tsv carries the path history forward.
PREVIOUS := $(shell ls releases 2>/dev/null | grep -vx '$(VERSION)' | sort -V | tail -1)
PREVIOUS_ARGS := $(if $(PREVIOUS),--previous-paths releases/$(PREVIOUS)/paths.tsv --previous-version $(PREVIOUS))

.PHONY: all validate build roundtrip check-previous release-files ids site clean

all: validate build

validate:
	$(PYTHON) scripts/validate.py

build: validate
	$(PYTHON) scripts/build.py --counts $(COUNTS) $(PREVIOUS_ARGS)

# Only meaningful for 1.0.0, whose content matches the Dfam 4.0 file.
roundtrip: build
	$(PYTHON) scripts/check_roundtrip.py

# No term of the last release may have disappeared. Compares with the
# newest release tag at or before this commit. On a release commit whose
# terms.tsv is untouched, that would be the release itself, so it looks
# one commit further back.
check-previous:
	@mkdir -p build; \
	at=HEAD; \
	if git describe --tags --exact-match --match 'v[0-9]*' --exclude '*-*' HEAD >/dev/null 2>&1 \
	   && git diff --quiet HEAD -- terms.tsv; then at=HEAD^; fi; \
	prev=$$(git describe --tags --abbrev=0 --match 'v[0-9]*' --exclude '*-*' $$at 2>/dev/null); \
	if [ -z "$$prev" ]; then echo "no earlier release tag; nothing to compare"; exit 0; fi; \
	git show "$$prev:terms.tsv" > build/previous-terms.tsv && \
	echo "comparing with $$prev" && \
	$(PYTHON) scripts/validate.py --previous build/previous-terms.tsv

# Keep the built files of the version being released. Commit them
# before tagging; the next version's build reads paths.tsv from here.
release-files: build
	mkdir -p releases/$(VERSION)
	cp build/TEClasses.tsv build/paths.tsv releases/$(VERSION)/

ids:
	$(PYTHON) scripts/assign_ids.py

# The explorer page (build/site/index.html): every release tag, plus any
# branch whose terms.tsv differs from all releases, shown as a draft.
# Reads them from git, so it needs the tags and branches fetched.
site:
	$(PYTHON) scripts/build_site.py

clean:
	rm -rf build
