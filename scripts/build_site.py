#!/usr/bin/env python3
"""Build the classification explorer and the editor page: HTML pages holding every version.

Each release tag (vX.Y.Z) is a version. A branch whose terms.tsv differs
from every release is shown as a draft, named by its VERSION file. The
page lets a reader pick a version and compare it with an earlier one.

All versions are read from git, so the page does not depend on which
branch is checked out. Remote branches (origin/*) are used when there
are any, otherwise local ones. The workflow in .github/workflows/pages.yml
runs this and publishes build/site/ with GitHub Pages.

Writes build/site/index.html (the explorer) and build/site/edit/index.html (the page
for proposing changes), both from the same data.

Run as: python3 scripts/build_site.py [--out build/site]
"""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# template -> page, relative to --out
PAGES = [("explorer.template.html", "index.html"), ("editor.template.html", os.path.join("edit", "index.html"))]
COUNTS = os.path.join(ROOT, "stats", "dfam-4.0-family-counts.tsv")
REPO_URL = "https://github.com/Dfam-consortium/dfam-classification"
RELEASE_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")

TERM_FIELDS = ["id", "label", "parent", "title", "definition", "hyperlink",
               "assignable", "rm_type", "rm_subtype", "status",
               "replaced_by", "consider", "comment"]
SYNONYM_FIELDS = ["id", "synonym", "scope"]
MAPPING_FIELDS = ["subject_id", "predicate_id", "object_label", "object_source"]
# A line under a version's name in the picker, where the version needs one.
NOTES = {"1.0.0": "the Dfam 4.0 classification"}


def git(*args, check=True):
    r = subprocess.run(["git", "-C", ROOT, *args], capture_output=True,
                       text=True, encoding="utf-8")
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r


def show(ref, name):
    """A file's text at a ref, or None when the ref does not have it."""
    r = git("show", f"{ref}:{name}", check=False)
    return r.stdout if r.returncode == 0 else None


def rows(text, fields):
    if text is None:
        return []
    lines = [ln for ln in io.StringIO(text) if not ln.startswith("#")]
    rd = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE, quotechar=None)
    return [[(r.get(f) or "").strip() for f in fields] for r in rd]


def semver(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", v)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def read_version(ref, kind, name, version):
    terms_text = show(ref, "terms.tsv")
    if terms_text is None:
        return None
    meta = git("log", "-1", "--format=%h %cs", ref).stdout.split()
    return dict(
        version=version, kind=kind, ref=name, commit=meta[0], date=meta[1],
        terms=rows(terms_text, TERM_FIELDS),
        synonyms=rows(show(ref, "synonyms.tsv"), SYNONYM_FIELDS),
        mappings=rows(show(ref, "mappings.sssom.tsv"), MAPPING_FIELDS),
        _sha=hashlib.sha256(terms_text.encode()).hexdigest())


def collect():
    versions = []
    for tag in git("tag", "--list", "v*").stdout.split():
        m = RELEASE_RE.match(tag)
        if m:
            v = read_version(f"refs/tags/{tag}", "release", tag, tag[1:])
            if v:
                v["key"] = v["version"]
                versions.append(v)
    versions.sort(key=lambda v: semver(v["version"]))
    released = {v["version"] for v in versions}
    seen = {v["_sha"] for v in versions}

    refs = git("for-each-ref", "--format=%(refname)", "refs/remotes/origin").stdout.split()
    refs = [r for r in refs if not r.endswith("/HEAD")] or \
        git("for-each-ref", "--format=%(refname)", "refs/heads").stdout.split()
    # main first, so that a draft also merged to main is named for main
    refs.sort(key=lambda r: (r.rsplit("/", 1)[-1] != "main", r))
    drafts = []
    for ref in refs:
        branch = re.sub(r"^refs/(remotes/origin|heads)/", "", ref)
        version = (show(ref, "VERSION") or "").strip()
        if not re.match(r"^\d+\.\d+\.\d+$", version):
            continue
        v = read_version(ref, "draft", branch, version)
        if not v or v["_sha"] in seen:
            continue
        seen.add(v["_sha"])
        v["key"] = version + ("-unreleased" if version in released else "-draft")
        drafts.append(v)
    keys = [v["key"] for v in drafts]
    for v in drafts:  # two branches preparing the same version
        if keys.count(v["key"]) > 1:
            v["key"] += "-" + re.sub(r"[^A-Za-z0-9._-]", "-", v["ref"])
    versions += sorted(drafts, key=lambda v: semver(v["version"]))

    release_ids = {t[0] for v in versions if v["kind"] == "release" for t in v["terms"]}
    for v in versions:
        v["note"] = NOTES.get(v["version"], "") if v["kind"] == "release" else ""
        if v["kind"] == "draft":
            v["provisional"] = sorted(t[0] for t in v["terms"] if t[0] not in release_ids)
        del v["_sha"]
    return versions


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "site"))
    args = ap.parse_args()

    versions = collect()
    if not versions:
        raise SystemExit("no version found: no release tag and no branch with terms.tsv")
    counts = {r[0]: int(r[1]) for r in rows(open(COUNTS, encoding="utf-8").read(), ["id", "count"]) if r[1]}
    latest = [v for v in versions if v["kind"] == "release"] or versions
    data = dict(repo=REPO_URL, fields=TERM_FIELDS, counts=counts, versions=versions,
                start=latest[-1]["key"])

    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    for tpl, page in PAGES:
        tpl = os.path.join(ROOT, "site", tpl)
        html = open(tpl, encoding="utf-8").read()
        if "/*__DATA__*/null" not in html:
            raise SystemExit(f"{tpl} has no /*__DATA__*/null placeholder")
        out = os.path.join(args.out, page)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(html.replace("/*__DATA__*/null", js))
    for v in versions:
        print(f"{v['key']:<20} {v['kind']:<8} {v['ref']:<10} {v['commit']} {v['date']}  {len(v['terms'])} terms")


if __name__ == "__main__":
    main()
