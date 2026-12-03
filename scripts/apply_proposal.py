#!/usr/bin/env python3
"""Apply proposals (change files from the editor page) to the classification.

Each file is applied in name order to terms.tsv, synonyms.tsv,
mappings.sssom.tsv and last-id, then moved to proposals/accepted/. A file
applies whole or not at all. Then:

- VERSION goes up if the proposals need a bigger bump than the version
  being prepared already has (docs/design.md section 7), and created_in
  and obsoleted_in follow it, as CONTRIBUTING.md asks.
- CHANGELOG.md gets a section per proposal under the version's heading.
- The result is validated as validate.py would; on any problem nothing
  is written.

With --check, nothing is written at all: the report says what the
proposals would change, or why they cannot be applied. Either way the
report goes to stdout and, with --report, to a Markdown file (the pull
request check posts it as a comment). docs/maintaining.md describes the
workflow around this script.

Run as: python3 scripts/apply_proposal.py [--check] [--report FILE] [PROPOSAL.tsv ...]
(default: every proposals/*.tsv)
"""

import argparse
import copy
import glob
import os
import re
import subprocess
import sys

import dfc
import proposals
import validate

PROPOSALS = os.path.join(dfc.ROOT, "proposals")
ACCEPTED = os.path.join(PROPOSALS, "accepted")
CHANGELOG = os.path.join(dfc.ROOT, "CHANGELOG.md")
COUNTS = os.path.join(dfc.ROOT, "stats", "dfam-4.0-family-counts.tsv")
TOKEN = "@@VERSION@@"   # stands in for the version until the bump is known


def semver(v):
    return tuple(int(x) for x in v.split("."))


def bump(v, level):
    major, minor, patch = v
    return {"major": (major + 1, 0, 0), "minor": (major, minor + 1, 0), "patch": (major, minor, patch + 1)}[level]


def latest_release():
    """The newest release tag's version, or None."""
    r = subprocess.run(["git", "-C", dfc.ROOT, "tag", "--list", "v*"], capture_output=True, text=True)
    tags = [t[1:] for t in r.stdout.split() if re.match(r"^v\d+\.\d+\.\d+$", t)]
    return max(tags, key=semver) if tags else None


def section_bounds(text, version):
    """(start, end) of the '## version' section in the changelog, or None."""
    m = re.search(rf"^## {re.escape(version)}\s*$", text, re.M)
    if not m:
        return None
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return m.start(), m.end() + nxt.start() if nxt else len(text)


def changelog_block(fname, meta, lines):
    who = meta.get("proposed by")
    about = meta.get("about")
    intro = " ".join(x for x in [f"Proposed by {who}." if who else "", about.rstrip(".") + "." if about else ""] if x)
    return f"### Proposal `{fname}`\n\n" + (intro + "\n\n" if intro else "") + "".join(f"- {l}\n" for l in lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--check", action="store_true", help="report only; write nothing")
    ap.add_argument("--report", help="also write the report to this Markdown file")
    args = ap.parse_args()
    files = args.files or sorted(glob.glob(os.path.join(PROPOSALS, "*.tsv")))

    terms, synonyms, mappings = dfc.read_terms(), dfc.read_synonyms(), dfc.read_mappings()
    with open(dfc.LAST_ID, encoding="utf-8") as fh:
        last_id = int(fh.read().strip())
    counts = {r["id"]: int(r["count"]) for r in dfc.read_tsv(COUNTS)[1] if r["count"]}
    prepared, released = dfc.read_version(), latest_release()

    report, applied, failed, level = {}, [], [], None   # report: file name -> its lines
    for path in files:
        fname = os.path.basename(path)
        meta, rows = proposals.read(path)
        before = copy.deepcopy((terms, synonyms, mappings, last_id))
        res, new_last = proposals.apply(rows, terms, synonyms, mappings, last_id, TOKEN, strict=True, counts=counts)
        if res.errors or not res.applied:
            terms, synonyms, mappings, last_id = before   # a file applies whole or not at all
            failed.append(fname)
            report[fname] = [f"### `{fname}`: cannot be applied\n"] + ([f"- {e}" for e in res.errors] or ["- It holds no edits."]) + [""]
            continue
        last_id = new_last
        if level is None or proposals.LEVELS.index(res.level) > proposals.LEVELS.index(level):
            level = res.level
        applied.append((path, fname, meta, res))

    # the version: high enough for every change since the last release
    version = prepared
    if applied and released:
        need = bump(semver(released), level)
        if semver(prepared) < need:
            version = ".".join(map(str, need))
    old = prepared if version != prepared and prepared != released else None
    for t in terms:
        for f in ("created_in", "obsoleted_in"):
            if t[f] == TOKEN or (old and t[f] == old):
                t[f] = version
        t["comment"] = t["comment"].replace(TOKEN, version)

    for path, fname, meta, res in applied:
        lines = proposals.describe(res, terms, counts)
        intro = changelog_block(fname, meta, []).split("\n\n")[1:-1]
        report[fname] = [f"### `{fname}`: applies cleanly, a {res.level} change\n"] + [i + "\n" for i in intro if i] \
            + [f"- {l}" for l in lines] + [""]
        res.lines = lines

    chk = validate.Checker()
    by_id = validate.check_terms(chk, dfc.TERM_FIELDS, terms, last_id) or {}
    validate.check_mappings(chk, dfc.MAPPING_FIELDS, mappings, by_id)
    validate.check_synonyms(chk, dfc.SYNONYM_FIELDS, synonyms, by_id)
    report = [line for path in files for line in report.get(os.path.basename(path), [])]
    if chk.errors:
        report.append("### The result does not validate\n")
        report += [f"- {e}" for e in chk.errors] + [""]

    ok = not files or (applied and not failed and not chk.errors)
    head = [f"## Proposal check: {'all clear' if ok else 'needs attention'}", ""]
    if applied:
        head.append(f"{len(applied)} of {len(files)} file(s) apply, a **{level}** change in all."
                    + (f" `VERSION` goes from {prepared} to {version}." if version != prepared
                       else f" `VERSION` stays {prepared}." if released else ""))
        head.append("")
    elif not files:
        head += ["No proposal files found.", ""]
    text = "\n".join(head + report).rstrip() + "\n"
    print(text)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(text)
    if args.check or chk.errors or not applied:
        sys.exit(0 if ok else 1)

    # keep each term's synonyms and mappings together, in ID order (stable, so existing rows keep their order)
    synonyms.sort(key=lambda s: dfc.id_number(s["id"]))
    mappings.sort(key=lambda m: dfc.id_number(m["subject_id"]))
    dfc.write_terms(terms)
    dfc.write_synonyms(synonyms)
    dfc.write_mappings(mappings)
    with open(dfc.LAST_ID, "w", encoding="utf-8") as fh:
        fh.write(f"{last_id}\n")
    with open(dfc.VERSION, "w", encoding="utf-8") as fh:
        fh.write(f"{version}\n")

    log = open(CHANGELOG, encoding="utf-8").read()
    if old and section_bounds(log, old):
        log = re.sub(rf"^## {re.escape(old)}\s*$", f"## {version}", log, count=1, flags=re.M)
    if not section_bounds(log, version):
        log = log.replace("# Changelog\n\n", f"# Changelog\n\n## {version}\n\n", 1)
    for path, fname, meta, res in applied:
        start, end = section_bounds(log, version)
        log = log[:end].rstrip("\n") + "\n\n" + changelog_block(fname, meta, res.lines) + log[end:].lstrip("\n")
    with open(CHANGELOG, "w", encoding="utf-8") as fh:
        fh.write(log)

    os.makedirs(ACCEPTED, exist_ok=True)
    for path, fname, meta, res in applied:
        os.replace(path, os.path.join(ACCEPTED, fname))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
