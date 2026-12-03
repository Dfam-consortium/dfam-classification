"""Apply a change file (a list of edits) to the classification tables.

A change file is a TSV with the columns in CHANGE_FIELDS. Lines starting
with '#' carry metadata as '# Key: value' (Base, Proposed by, About). The
editor page (site/editor.template.html) writes them, scripts/apply_proposal.py
applies them, and the 2.0.0 reconciliation applies its own change list
with the same code.

Actions, with what the proposal column holds:
  add       parent REF. rm_after is the new term's RepeatMasker type/subtype.
  move      parent REF -> REF
  rename    label OLD -> NEW
  relabel   rm OLD -> NEW, with rm_before and rm_after
  reassign  families -> REF. Changes no table: families move in Dfam.
  merge     replaced_by REF
  retire    consider REF
  synonym   SCOPE synonym: NAME, or synonym scope OLD -> NEW: NAME
  text      title, definition or hyperlink, with the old value in before
            and the new one in after
  mapping   add|remove PREDICATE SOURCE: LABEL
  revise    nothing; the note is added to the term's comment
REF is 'DFC:0000123 (Label)', 'new Label' for a term added earlier in the
same file, or '(top level)'.

With strict=True, which is how proposals are applied, every edit must
find what it expects: the label in each REF, a move's old parent, a text
edit's old value, a rename's old label, a relabel's old type/subtype. Two
proposals made from the same version therefore cannot quietly undo each
other: the second one to be applied is refused, and the report says what
changed in between.
"""

import csv
import re

import dfc

CHANGE_FIELDS = ["change", "action", "term", "label", "proposal", "rm_before",
                 "rm_after", "status", "sheet_rows", "note", "before", "after"]
TEXT_FIELDS = {"title": "Title", "definition": "Description", "hyperlink": "Hyperlink"}
LEVELS = ["patch", "minor", "major"]
REF_RE = re.compile(r"^(DFC:\d{7}) \((.+)\)$")
SYN_RE = re.compile(r"^(?:(\w+) synonym|synonym scope (\w+) -> (\w+)): (.+)$")
MAP_RE = re.compile(r"^(add|remove) (\S+) ([^:]+): (.+)$")
LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
TE = "Interspersed_Repeat;Transposable_Element;"


class Refused(Exception):
    """An edit that does not fit the tables as they are."""


def read(path):
    """A change file's metadata ({'about': ..., ...}) and rows."""
    meta, lines = {}, []
    with open(path, encoding="utf-8", newline="") as fh:
        for line in fh:
            if line.startswith("#"):
                m = re.match(r"^#\s*([^:]+):\s*(.*?)\s*$", line)
                if m:
                    meta[m.group(1).strip().lower()] = m.group(2)
            elif line.strip():
                lines.append(line)
    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE, quotechar=None)
    rows = [{f: (r.get(f) or "").strip() for f in CHANGE_FIELDS} for r in reader]
    return meta, rows


def rm_of(t):
    return "/".join(x for x in (t["rm_type"], t["rm_subtype"]) if x)


def short(path):
    return path.removeprefix(TE)


class Result:
    def __init__(self):
        self.applied = []   # (row, details) in order
        self.errors = []    # messages
        self.skipped = []   # rows whose status is not 'ready'
        self.level = None   # 'patch', 'minor' or 'major'; None when nothing applied

    def raise_level(self, level):
        if self.level is None or LEVELS.index(level) > LEVELS.index(self.level):
            self.level = level

    def by_action(self, action):
        return [(r, d) for r, d in self.applied if r["action"] == action]


def apply(rows, terms, synonyms, mappings, last_id, version, *, strict=False,
          frozen_paths=None, counts=None):
    """Apply the rows in order, changing terms, synonyms and mappings in place.

    version goes into created_in and obsoleted_in. frozen_paths gives the
    last_path of a retired term (default: its path just before retirement).
    Returns (Result, last_id). A refused row changes nothing, and the rows
    after it are still tried.
    """
    res = Result()
    by_id = {t["id"]: t for t in terms}
    new_ids = {}
    counts = counts or {}

    def paths():
        return dfc.paths_by_id([t for t in terms if t["id"]])

    def kids(pid):
        return [t for t in terms if t["status"] == "active" and t["parent"] == pid]

    def name(tid):
        return f"{tid} {by_id[tid]['label']}" if tid else "the top level"

    def ref(text):
        text = text.strip()
        if text == "(top level)":
            return ""
        if text.startswith("new "):
            if text[4:] not in new_ids:
                raise Refused(f"{text!r} is not added earlier in the list")
            return new_ids[text[4:]]
        m = REF_RE.match(text)
        if not m or m.group(1) not in by_id:
            raise Refused(f"cannot find {text!r}")
        t = by_id[m.group(1)]
        if strict and t["label"] != m.group(2):
            raise Refused(f"{t['id']} is now called {t['label']}, not {m.group(2)}")
        if t["status"] != "active":
            raise Refused(f"{name(t['id'])} is retired")
        return t["id"]

    def target(c):
        tid = c["term"] or new_ids.get(c["label"])
        if not tid or tid not in by_id:
            raise Refused("no such term")
        t = by_id[tid]
        if t["status"] != "active":
            raise Refused(f"{name(tid)} is already retired")
        # the label column holds the term's label at that point in the list (a rename row: the new one)
        if strict and c["term"] and c["action"] != "rename" and t["label"] != c["label"]:
            raise Refused(f"{tid} is now called {t['label']}, not {c['label']}")
        return t

    def check_label(label, parent, self_id):
        if not strict:
            return
        if not LABEL_RE.match(label):
            raise Refused(f"{label!r}: use letters, digits and - _ . only, with no spaces")
        for k in kids(parent):
            if k["id"] != self_id and k["label"].lower() == label.lower():
                raise Refused(f"{name(parent)} already has a subterm called {k['label']}")

    def check_rm(rm, self_id):
        if not strict or not rm:
            return
        for t in terms:
            if t["status"] == "active" and t["id"] != self_id and rm_of(t).lower() == rm.lower():
                raise Refused(f"{name(t['id'])} already uses {rm}")

    def set_rm(t, rm):
        t["rm_type"], _, t["rm_subtype"] = rm.partition("/")
        t["assignable"] = "true" if rm else "false"

    for c in rows:
        if c["status"] and c["status"] != "ready":
            res.skipped.append(c)
            continue
        a, prop, d = c["action"], c["proposal"], {}
        try:
            if a == "add":
                if c["label"] in new_ids:
                    raise Refused("two new terms share this label")
                parent = ref(prop.removeprefix("parent "))
                check_label(c["label"], parent, None)
                check_rm(c["rm_after"], None)
                last_id += 1
                t = dict.fromkeys(dfc.TERM_FIELDS, "")
                t.update(id=dfc.format_id(last_id), label=c["label"], parent=parent,
                         placeholder="false", status="active", created_in=version)
                set_rm(t, c["rm_after"])
                terms.append(t)
                by_id[t["id"]] = t
                new_ids[c["label"]] = t["id"]
                level = "minor"
            elif a == "move":
                t = target(c)
                old, new = prop.removeprefix("parent ").rsplit(" -> ", 1)
                if strict and ref(old) != t["parent"]:
                    raise Refused(f"{t['label']} has moved since: its parent is now {name(t['parent'])}")
                parent = ref(new)
                p = parent
                while p:
                    if p == t["id"]:
                        raise Refused(f"{t['label']} cannot move under itself or one of its subterms")
                    p = by_id[p]["parent"]
                check_label(t["label"], parent, t["id"])
                d["from"] = paths()[t["id"]]
                t["parent"] = parent
                level = "minor"
            elif a == "rename":
                t = target(c)
                before, after = prop.removeprefix("label ").split(" -> ")
                if t["label"] != before or after != c["label"]:
                    raise Refused(f"its label is {t['label']}, not {before}")
                check_label(after, t["parent"], t["id"])
                d["from"] = before
                t["label"] = after
                level = "minor"
            elif a == "relabel":
                t = target(c)
                if rm_of(t) != c["rm_before"]:
                    raise Refused(f"its RepeatMasker type/subtype is {rm_of(t) or 'none'}, not {c['rm_before'] or 'none'}")
                check_rm(c["rm_after"], t["id"])
                set_rm(t, c["rm_after"])
                level = "major" if c["rm_before"] else "minor"
            elif a == "reassign":
                t = target(c)
                d["to"] = ref(prop.removeprefix("families -> "))
                level = "minor"
            elif a in ("merge", "retire"):
                t = target(c)
                field, text = ("replaced_by", prop.removeprefix("replaced_by ")) if a == "merge" \
                    else ("consider", prop.removeprefix("consider "))
                to = ref(text)
                if to == t["id"]:
                    raise Refused("a term cannot point at itself")
                if strict and kids(t["id"]):
                    raise Refused(f"{t['label']} still has subterms; move them first")
                last = (frozen_paths or {}).get(t["id"]) or paths()[t["id"]]
                t.update(status="obsolete", obsoleted_in=version, last_path=last)
                t[field] = to
                level = "major"
            elif a == "synonym":
                t = target(c)
                m = SYN_RE.match(prop)
                if not m:
                    raise Refused(f"cannot read {prop!r}")
                scope, syn = m.group(1) or m.group(3), m.group(4)
                if scope not in dfc.SYNONYM_SCOPES:
                    raise Refused(f"unknown scope {scope!r}")
                row = next((s for s in synonyms if s["id"] == t["id"] and s["synonym"] == syn), None)
                if m.group(2):
                    if not row or row["scope"] != m.group(2):
                        raise Refused(f"no {m.group(2)} synonym {syn!r} to change")
                    row["scope"] = scope
                elif row:
                    raise Refused(f"synonym {syn!r} is already there")
                else:
                    synonyms.append({"id": t["id"], "synonym": syn, "scope": scope, "comment": ""})
                d.update(scope=scope, synonym=syn, changed=bool(m.group(2)))
                level = "minor"
            elif a == "text":
                t = target(c)
                f = prop
                if f not in TEXT_FIELDS:
                    raise Refused(f"cannot edit {f!r}")
                if strict and t[f] != c["before"]:
                    raise Refused(f"its {TEXT_FIELDS[f].lower()} changed since the proposal was made; it is now "
                                  + (f"“{t[f]}”" if t[f] else "empty"))
                if f == "hyperlink" and c["after"] and not re.match(r"^https://\S+$", c["after"]):
                    raise Refused("a hyperlink must start with https:// and have no spaces")
                t[f] = c["after"]
                level = "patch"
            elif a == "mapping":
                t = target(c)
                m = MAP_RE.match(prop)
                if not m:
                    raise Refused(f"cannot read {prop!r}")
                op, pred, src, label = m.groups()
                pred = pred if ":" in pred else "skos:" + pred
                same = [x for x in mappings if x["subject_id"] == t["id"] and x["predicate_id"] == pred
                        and x["object_source"] == src and x["object_label"] == label]
                if op == "add":
                    if same:
                        raise Refused(f"it already maps to {src} {label}")
                    mappings.append({"subject_id": t["id"], "subject_label": t["label"], "predicate_id": pred,
                                     "object_label": label, "object_source": src,
                                     "mapping_justification": "semapv:ManualMappingCuration", "comment": ""})
                else:
                    if not same:
                        raise Refused(f"it has no {src} mapping {label}")
                    mappings.remove(same[0])
                d.update(op=op, source=src, object=label)
                level = "minor"
            elif a == "revise":
                t = target(c)
                t["comment"] = " ".join(x for x in (t["comment"], f"{version}: {c['note']}") if x)
                level = "patch"
            else:
                raise Refused("unknown action")
        except Refused as e:
            res.errors.append(f"{c['change'] or '?'} ({a} {c['label']}): {e}")
            continue
        d["id"] = t["id"]
        res.applied.append((c, d))
        res.raise_level(level)

    # a retirement must leave nothing active below it, and every pointer must lead to an active term
    for t in terms:
        if t["status"] == "active" and t["parent"] and by_id[t["parent"]]["status"] != "active":
            res.errors.append(f"{name(t['id'])} is active under the retired {name(t['parent'])}; move it first")
        for s in filter(None, [t["replaced_by"]] + [x.strip() for x in t["consider"].split(",")]):
            if s in by_id and by_id[s]["status"] != "active":
                res.errors.append(f"{name(t['id'])} points at {name(s)}, which is retired as well")
    for m in mappings:
        if m["subject_id"] in by_id:
            m["subject_label"] = by_id[m["subject_id"]]["label"]
    return res, last_id


def describe(res, terms, counts=None):
    """One changelog line per applied edit, in plain words."""
    by_id = {t["id"]: t for t in terms}
    path = dfc.paths_by_id([t for t in terms if t["id"]])
    counts = counts or {}

    def name(tid):
        return f"{tid} {by_id[tid]['label']}" if tid else "the top level"

    def fams(tid):
        n = counts.get(tid, 0)
        return f" ({n:,} Dfam 4.0 {'family' if n == 1 else 'families'})" if n else ""

    lines = []
    for c, d in res.applied:
        a, tid = c["action"], d["id"]
        t = by_id[tid]
        if a == "add":
            line = f"Added {tid} `{short(path[tid])}`, {rm_of(t) or 'a grouping with no RepeatMasker type/subtype'}."
        elif a == "move":
            line = f"Moved {name(tid)} from `{short(d['from'])}` to `{short(path[tid])}`."
        elif a == "rename":
            line = f"Renamed {tid} {d['from']} to {t['label']}."
        elif a == "relabel":
            line = f"{name(tid)}: RepeatMasker type/subtype {c['rm_before'] or 'none'} to {c['rm_after'] or 'none'}."
        elif a == "reassign":
            line = f"The families of {name(tid)} go to {name(d['to'])}{fams(tid)}."
        elif a == "merge":
            line = f"Merged {name(tid)} into {name(t['replaced_by'])}{fams(tid)}."
        elif a == "retire":
            line = f"Retired {name(tid)}; consider {name(t['consider'])}{fams(tid)}."
        elif a == "synonym":
            line = (f"{name(tid)}: {d['synonym']} is now a {d['scope']} synonym." if d["changed"]
                    else f"Added {d['scope']} synonym {d['synonym']} to {name(tid)}.")
        elif a == "text":
            f = TEXT_FIELDS[c["proposal"]]
            line = f"{f} of {name(tid)}: " + (f"“{c['after']}”" if c["after"] else "removed.")
        elif a == "mapping":
            line = f"{'Added' if d['op'] == 'add' else 'Removed'} the {d['source']} mapping {d['object']} on {name(tid)}."
        else:
            line = f"{name(tid)}: {c['note']}"
        if c["note"] and a != "revise":
            line += f" Reason: {c['note'].rstrip('.')}."
        lines.append(line)
    return lines
