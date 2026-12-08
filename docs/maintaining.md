# Maintaining the classification

This is for the people who look after the classification: reviewing and
merging proposals, releasing versions, and fixing things when an
automatic step fails. Curators who only propose changes need none of it;
the editor page explains itself. `docs/design.md` gives the reasons
behind the rules, and `CONTRIBUTING.md` covers editing the files by hand.

## How a change gets in

```
curator                     GitHub                                   maintainer
-------                     ------                                   ----------
editor page (/edit/)
  edits, checked as made
  Review and submit  ──►  pull request adding proposals/<file>.tsv
                            proposal-check: applies it to a copy,
                            comments on the pull request  ─────────►  reads the comment,
                                                                      merges (or asks for changes)
                            proposal-apply: applies it, moves it
                            to proposals/accepted/, commits
                            pages: rebuilds the explorer and editor
```

1. A curator opens the editor page, picks the version to edit, and makes
   their edits. The page refuses anything the rules forbid, such as a
   deleted term, a duplicate RepeatMasker type/subtype, or a name that
   clashes with a sibling. It keeps the edits in that browser until the
   curator clears them. After **Open on GitHub** it reminds them, there
   and on later visits, to clear edits they have submitted, so the same
   edits are not sent twice.
2. **Review and submit** opens GitHub's "new file" page with a change file
   filled in under `proposals/`, on the branch the version came from:
   `main` for a release, the draft's own branch (such as `2.0.0`) for a
   draft. The curator saves it as a new branch and opens a pull request.
   They need a GitHub account with write access to the repository. Without
   write access GitHub tries to fork the repository instead; that route
   has failed for at least one outside visitor and is not supported. GitHub
   also offers people with write access "Commit directly to the branch".
   The editor tells them not to pick it: a file committed that way is not
   applied (step 5).
3. The **proposal-check** workflow applies the file to a copy of the
   branch as it is now, not as it was when the curator started, and
   comments with the result. The comment lists every edit in plain words,
   the size of the change (patch, minor or major) and what `VERSION`
   will become. It says plainly when a file cannot be applied, and why.
4. A maintainer reads the comment and merges, or asks for changes in the
   pull request.
5. The **proposal-apply** workflow first checks that the file came in
   through a merged pull request into that branch, and leaves any file
   that did not in `proposals/` (see "When a proposal does not apply").
   It applies the file to the branch, moves
   it to `proposals/accepted/`, and commits the changed
   `terms.tsv`, `synonyms.tsv`, `mappings.sssom.tsv`, `last-id`,
   `VERSION` and `CHANGELOG.md` as `github-actions[bot]`.
6. The **pages** workflow runs after it and republishes the explorer and
   the editor, so the change shows on the site within a few minutes.

## The pieces

| File | What it does |
|---|---|
| `site/editor.template.html` | The editor page. Applies edits in the browser and writes the change file. |
| `site/explorer.template.html` | The explorer page. |
| `scripts/build_site.py` | Builds both pages, with every release tag and draft branch inside (`make site`). |
| `scripts/proposals.py` | Applies a change file to the tables, checking each edit. Shared by everything below. |
| `scripts/apply_proposal.py` | Applies or checks the files in `proposals/`; raises `VERSION`; writes the changelog. |
| `.github/workflows/proposal-check.yml` | Runs `apply_proposal.py --check` on a pull request's new proposal files, and comments. |
| `.github/workflows/proposal-apply.yml` | Runs `apply_proposal.py` after a merge to `main` or a version branch, on the files that came through a merged pull request, and commits. |
| `.github/workflows/pages.yml` | Rebuilds and publishes the site after a push to `main`, a validate, release or proposal-apply run, hourly, or by hand. |
| `.github/workflows/validate.yml` | Runs `make` and `make check-previous` on every pull request and on pushes to `main` and version branches. |
| `.github/workflows/release.yml` | Publishes a GitHub release when a version tag is pushed. |
| `proposals/` | Change files waiting to be applied. Normally empty: a file sits here only between merge and apply, or when it could not be applied. |
| `proposals/accepted/` | Every applied change file, kept as the record of who proposed what. |

## Reviewing a proposal

The check's comment is the review copy: it lists each edit in plain
words. To see the file itself, open **Files changed** in the pull request.
Things worth a second look:

- **Merges and retirements.** These make a major version. The comment
  gives the number of Dfam families on a retired term. A merge sends them
  to the surviving term. A retirement points readers to another term, but
  its families need a curator to move them in Dfam.
- **A changed RepeatMasker type/subtype** on an existing term is also
  major, because RepeatMasker output and Dfam annotations use it.
- **New terms** get their ID only when they are applied, so two pull
  requests that each add a term cannot claim the same ID.
- **The "Reason" text** comes from the curator and goes into the
  changelog as written.

To change a proposal before merging, either ask the curator to make a new
one, or edit the file in the pull request with GitHub's editor. The
columns are described below. Each push reruns the check.

## When a proposal does not apply

Every edit records what it expects to find: a rename the old name, a move
the old parent, a text edit the old text, a change of RepeatMasker
type/subtype the old one, and every reference to another term that term's
name. If something changed in between, usually because another proposal
was merged first, the edit is refused rather than applied on top. A file
applies whole or not at all.

- **At the check, before merging.** The comment names each edit that no
  longer fits and what it found instead. The simplest fix is for the
  curator to make the edits again in the editor page, which now starts
  from the current version, and submit a new file; close the old pull
  request. A maintainer can also edit the file in the pull request: for a
  text edit, put the current text in the `before` column.
- **At apply, after merging.** This happens when two pull requests were
  merged close together and the second clashes with the first. The run
  fails, the file stays in `proposals/`, and the run's summary says why.
  Fix the file on the branch, or delete it and ask for a new proposal.
  Then rerun **proposal-apply** from the Actions tab (Run workflow, pick
  the branch). Other files in the same run that did apply are committed.
- **Committed directly, without a pull request.** The file stays in
  `proposals/`, nothing in it is applied, and the run fails with "not
  applied, it did not come through a pull request". Every later run on
  that branch fails the same way until the file is dealt with. Either
  delete it from the branch and submit it again with a pull request, or,
  if a maintainer committed it on purpose, rerun **proposal-apply** by
  hand with "Also apply files committed directly" ticked.

## The change file

A tab-separated file. Lines starting with `#` are metadata (`# Base:`,
`# Proposed by:`, `# About:`) and are ignored when applying, apart from
appearing in the changelog. The columns:

| Column | Meaning |
|---|---|
| `change` | A row number such as `P003`, used in messages. |
| `action` | What to do; see below. |
| `term` | The term's ID. Empty for a term added earlier in the same file, which is then named by `label`. |
| `label` | The term's name at that point in the file. A rename row has the new name. |
| `proposal` | The details, by action. |
| `rm_before`, `rm_after` | RepeatMasker type/subtype, for `add` (`rm_after` only) and `relabel`. |
| `status` | `ready`. Other values are skipped. |
| `sheet_rows` | Unused here. It exists for the 2.0.0 reconciliation list, which uses the same format. |
| `note` | The curator's reason. It goes into the changelog. |
| `before`, `after` | The old and new text, for `text`. |

| Action | `proposal` holds | Effect |
|---|---|---|
| `add` | `parent REF` | A new term; it can take families if it has a RepeatMasker type/subtype. |
| `move` | `parent REF -> REF` | A new parent. The ID and families stay. |
| `rename` | `label OLD -> NEW` | A new name. The editor adds the old name as an exact synonym in the next row. |
| `relabel` | `rm OLD -> NEW` | A new RepeatMasker type/subtype. With none, the term becomes a grouping. |
| `merge` | `replaced_by REF` | Retires the term in favour of another, which takes its families. |
| `retire` | `consider REF` | Retires the term and points readers to another. |
| `synonym` | `SCOPE synonym: NAME` | Adds a synonym (scope exact, narrow, broad or related). |
| `text` | `title`, `definition` or `hyperlink` | Replaces that field: `before` must match, `after` is the new value. |
| `mapping` | `add\|remove PREDICATE SOURCE: LABEL` | Adds or removes a mapping, such as `add closeMatch Wicker: DTT`. |
| `revise` | anything | Adds the note to the term's comment. |
| `reassign` | `families -> REF` | Changes no table; tells Dfam curators where a term's families go. |

`REF` is `DFC:0000123 (Name)` for an existing term, `new Name` for a term
added earlier in the same file, or `(top level)`. A retired term is never
deleted: it keeps its row, marked obsolete, with `obsoleted_in`,
`last_path` and `replaced_by` or `consider` filled in.

## Versions and the changelog

`VERSION` holds the version being prepared. `apply_proposal.py` raises it
when a proposal needs a bigger step since the last release tag than it
already has (`docs/design.md` section 7):

| The proposals include | Step |
|---|---|
| a merge or retirement, or a change to an existing term's RepeatMasker type/subtype | major |
| a new, moved or renamed term, a synonym, a mapping, or a RepeatMasker type/subtype for a grouping | minor |
| only titles, descriptions, links or comments | patch |

So right after releasing 2.0.0, the first new term makes `VERSION` 2.1.0,
and a later retirement makes it 3.0.0. When the version goes up,
`created_in` and `obsoleted_in` of the rows that named the old prepared
version follow it, and so does its changelog heading.

Each applied proposal adds a `### Proposal <file>` section under the
version's `##` heading in `CHANGELOG.md`, with who proposed it, what it
is about, and one line per edit. Before a release, read that section
through. You can add a short summary at its top, or merge the per-proposal
lists. The release workflow publishes that section as the release notes.

## Before 2.0.0 is released: the draft branch

Until 2.0.0 is released, the classification being prepared lives on
branch `2.0.0`, not `main`. Its `terms.tsv` is rebuilt from the 1.0.0
files and the reconciliation change list (`reconciliation/changes.tsv`,
kept outside this repository) by `reconciliation/scripts/apply_changes.py`.
Proposals against the 2.0.0 draft are applied to branch `2.0.0` as usual.
`apply_changes.py` then reapplies everything in `proposals/accepted/`
after the change list on every rebuild, so a rebuild keeps them. If an
accepted proposal no longer fits after a rebuild, `apply_changes.py` says
so, leaves it out and exits with an error. Resolve it the same way as a
proposal that does not apply.

Two consequences while this lasts:

- The IDs of terms added by proposals come after those of the change
  list, so they can shift when the change list gains a new term. All
  IDs added since 1.0.0 are provisional until 2.0.0 is tagged anyway.
- Branch `2.0.0` needs the scripts and workflows from `main`. Merge `main`
  into `2.0.0` after changing any of them.

At release, merge `2.0.0` into `main` and tag it. From then on proposals
go to `main`, which is what the editor offers for a released version.

## Releasing

As in `CONTRIBUTING.md`, with one more step at the start: check that
`proposals/` holds no unapplied files, and that the open pull requests are
either merged or deliberately left for the next version.

## Settings the workflows need

- **Pages:** Settings > Pages > Source must be "GitHub Actions".
- **Committing from a workflow:** `proposal-apply` pushes with the
  workflow's own token, using the `contents: write` permission it
  declares. If `main` or `2.0.0` is protected so that every change needs a
  pull request, allow GitHub Actions to bypass that rule (Settings >
  Rules), or the push is refused.
- **Finding the pull request:** `proposal-apply` asks GitHub which pull
  request each file's commit came from, using the `pull-requests: read`
  permission it declares.
- **A push by a workflow starts no other workflow** (GitHub's rule), so
  `pages` and `validate` are not triggered by the bot's commit directly.
  `pages` listens for `proposal-apply` finishing instead, and
  `proposal-apply` runs `make` and `make check-previous` itself before
  committing.

## Running things by hand

From the repository root:

```
python3 scripts/apply_proposal.py --check              # what the files in proposals/ would do
python3 scripts/apply_proposal.py --check FILE.tsv     # one file, anywhere
python3 scripts/apply_proposal.py                      # apply them (no pull-request check: that is in the workflow)
make && make check-previous                            # validate and build
make site                                              # build the explorer and editor into build/site/
```

`make site` reads every version from git, so fetch first (`git fetch
--tags origin`). Open `build/site/index.html` for the explorer and
`build/site/edit/index.html` for the editor.

## Things the editor cannot do yet

Remove a synonym, change a synonym's scope, split a term into several, or
record a `reassign` or `revise`. Make those by hand (`CONTRIBUTING.md`),
or write a change file directly and submit it like a proposal.
