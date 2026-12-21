#!/usr/bin/env python3
"""The replay corpus of the sequential R5 gate, built from its archived records.

R5 Gate v2 Phase A.2 (opensrm-6kqs.2; nthlayer/docs/superpowers/specs/
2026-11-03-r5-gate-v2-nthlayer-spec.md section 3 item 2, section 6). cúramóir's
batched gate is replayed against this corpus to show it catches what the
sequential gate caught.

One entry per archived gate record and repo (spec v1.1, section 6):
``<out>/opensrm-<stem>/``, the record's stem as the directory, with
``-<repo>`` appended when one record gated several repos. Each holds the light
files:

- ``meta.json``: bead, ``record`` (the stem), ``archive`` (its file),
  ``record_repos``, repo, ``part`` (the stem's suffix after the bead id), base
  and head (full SHAs) and their trees (``record_head`` when an escape moved
  the head, ``unavailable`` when the local repo lacks one), ``synthetic_base``
  and ``synthetic_head`` and ``bundle: {repo, sha256}`` (with --bundles),
  ``sequential_steps`` (null on a multi-repo sub-entry, which the archive
  cannot split) and ``record_sequential_steps``, ``bead_sequential_steps``,
  ``fidelity``, ``blocking_findings``, ``escape``, ``brief_source``, the
  roster, lens order, per-lens severity counts per review and r5_baseline's
  per-lens totals (``baseline``).
- ``brief.md``: what the reviewers were given, by BRIEF_SOURCES; absent when
  the source is none.
- ``diff.patch``: ``git diff base head``.
- ``recorded.json``: the gate's rounds per lens, with its blocking findings
  in the section 6 schema where they are known, ``cross_repo_findings``, and
  the escaped finding for the two escapes.

With ``--bundles``, the heavy part: one git bundle per repo holding each
entry's base and head trees as two synthetic commits (tree SHAs exact, commit
SHAs synthetic and deterministic), and ``bundles.json`` (repo, sha256, size,
release tag, URL), written to --bundles and, beside the entries, to --out.
The bundles are release assets on CORPUS_REPO under the --release-tag
``corpus-v<N>`` (one release per corpus version, never edited after
publication); they are never committed, and the harness needs nothing of that
repo's git content. A rebuild under a tag that the manifest in --bundles or
beside the entries in --out already names must reproduce its bundles byte for
byte; a changed corpus is a new N.

Publishing a corpus version (CLAUDE.md rule 4) is one command, run by hand
once the build has exited 0, from the front-door commit that built it; the
assets are the bundles alone (bundles.json goes beside the entries, not in the
release), and --latest=false keeps the meta-package the latest release:

    gh release create corpus-v<N> <bundles DIR>/*.bundle --repo rsionnach/nthlayer \
        --target <front-door commit> --latest=false --title corpus-v<N> \
        --notes "R5 replay corpus bundles; bundles.json lists each sha256"

A published release is never edited (no gh release upload --clobber, no
delete and re-create): a changed corpus is built and published as a new N.

Fidelity is provenance (FIDELITIES), decided once per record, never an
exclusion; ``blocking_findings`` (an integer, null when the archive's
severities are incomplete) is what it found, and 0 is a clean entry:

- ``recorded``: the reviewer's own findings, extracted from its report (the
  private archive below) and accepted only if every blocking iteration's
  extraction passes check_extraction and its CRITICAL and IMPORTANT counts
  equal the archive's. A finding carries a claim, and a path and range only
  where the report gave them.
- ``derived``: path and range from the lens's fix-commit hunks, claim from
  its severity bullet, one-to-one only.
- ``counts_only``: counts, lens order, iterations and steps; nothing finer.
  Every clean record is counts_only: no extraction is made of a clean review.

A multi-repo record's findings go to the entry whose repo holds their path
(for a derived one, the repo its fix commit was made in); one no single repo
holds is listed under ``cross_repo_findings`` in every sub-entry.

Before anything is published, the text taken from the private archive (a
brief, a recorded finding's claim and reported path) is masked by
mask_workspace: Claude Code's temp directories become ``<claude-tmp>``, the
workspace's absolute path ``<workspace>`` and the home directory ``~``, each
only at a path boundary. An entry whose brief or recorded findings still name
the home directory afterwards, as a path or as its dash-spelled slug, is
refused (exit 2), naming the form and the file but not the path.

Inputs: the archives (``--archive-dir``, the workspace's ``.claude/``), the
member repos (``--workspace``), and the private archive (``--private-dir``,
``.claude/r5-handbacks/``): reviewer reports, their extractions and briefs,
taken from session transcripts. Only findings and briefs leave it; the
conversation around them never does. Without it no entry is recorded.

Standard library only (and git), like r5_baseline.py, which it imports.

Usage:
    python3 scripts/r5_corpus.py --out DIR [--bundles DIR --release-tag corpus-vN] [--archive-dir DIR]
        [--workspace DIR] [--private-dir DIR] [--no-bd]

Exit codes: 0 corpus written · 2 any one of these: a usage error, a record
r5_baseline refuses (RecordError), or an input it cannot turn into an entry
without guessing (CorpusError): a record with no diff_range, a reviewer report
whose sha256 differs from its index, a KNOWN_ESCAPES key matching no corpus
entry or whose lines are not in the tree the entry carries, two KNOWN_ESCAPES
keys matching one entry, a grouped gate in a build for corpus-v1, or a git
command that fails.

Grouped gates (opensrm-thm6.7; spec section 6 v1.20). A grouped record's target
bead is its batch bead and its ``members`` are the beads gated together. Its
entry is one entry, like any record's, and carries none of ``members``,
``batch_size`` or ``dropped``: a reader takes them from the entry's
``record``. An escape is traced to the bead whose change missed it, which in a
grouped gate is a member, so KNOWN_ESCAPES is looked up under each member's key
first, then the batch's. corpus-v1 is published and frozen, and holds no
grouped gate: a build under ``--release-tag corpus-v1`` that would include one
is refused, so grouped records enter corpus-v2 and later only.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r5_baseline  # noqa: E402  (a sibling script, not a package)
import r5_findings  # noqa: E402  (the section 6 normaliser)

SCHEMA_VERSION = 1
FIDELITIES = ("recorded", "derived", "counts_only")
BRIEF_SOURCES = ("reviewer_prompt", "bead", "plan_doc", "none")
# The blocking roster from 2026-08-28 to 2026-11-12; excellence is advisory, and
# clarity too from 2026-11-12 (opensrm-6kqs.11), which a record says in its own
# advisory_passes (blocking_lenses).
BLOCKING = r5_baseline.LENS_ORDER[:4]
# One release per corpus version, in the front door's corpus-v* tag namespace
# (its CLAUDE.md rule 4); no workflow there runs on it. --release-tag names the
# version, corpus-v<N>.
TAG_PREFIX = "corpus-v"
BD_TIMEOUT_S = 60
CORPUS_REPO = "rsionnach/nthlayer"
BUNDLE_URL = "https://github.com/" + CORPUS_REPO + "/releases/download/{tag}/{name}"
# The prefix of write_bundles' staging directory inside --bundles; a killed
# run's is found, and removed, by it.
STAGING_PREFIX = ".staging-"

# Synthetic commits are fixed in identity and time, so the same trees give the
# same commit SHAs on every run.
SYNTHETIC_ENV = {
    "GIT_AUTHOR_NAME": "r5-corpus", "GIT_AUTHOR_EMAIL": "r5-corpus@invalid",
    "GIT_COMMITTER_NAME": "r5-corpus", "GIT_COMMITTER_EMAIL": "r5-corpus@invalid",
    "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+0000",
}

# The two beads whose gates missed a finding found later (spec section 6). The
# missed finding is known data, keyed (bead, repo), the bead a member's id when
# its gate was grouped (escape_for), its text taken from
# docs/r5-gate.md and its location from the gated tree named here. A key that
# matches no entry is refused (exit 2), since a mistyped one would drop an
# escape silently.
#
# An entry may also carry ``determined``: when Rob confirmed the escape, an
# ISO-8601 time with its offset. test/reviewer_adapter.py emits the gate's
# ``incorrect`` nthlayer.outcome at that time (A1 section 4.3 T1: an outcome's
# Timestamp is when its ground truth was determined), and no outcome for an
# entry without one (opensrm-qfdv). The two below have none: neither gate's
# record holds a verdict, so neither is a gate decision to give an outcome.
#
# And ``gate_head``: a prefix (7 to 40 lower-case hex) of the verdict head_sha
# of the one gate that missed the escape. A bead that passed more than one
# gate needs it, or the adapter gives none of them an outcome (opensrm-ipem).
KNOWN_ESCAPES = {
    ("opensrm-oh27", "nthlayer-workers"): {
        "lens": "provenance", "severity": "CRITICAL",
        "path": "src/nthlayer_workers/learn/retrospective.py", "start_line": 321, "end_line": 326,
        "at_commit": "6605897",
        "claim": "The predicate tests spec.slos as a list, but v1 writes a mapping and v2 has no"
                 " such key, so the branch never fires for a real manifest; every fixture uses"
                 " the same unreal shape.",
    },
    ("opensrm-ih0v", "nthlayer-common"): {
        "lens": "provenance", "severity": "CRITICAL",
        "path": "tests/test_manifest_v2_archetypes.py", "start_line": 50, "end_line": 53,
        "at_commit": "28d7add",
        "claim": "The module-level skipif skips the whole module when the layout-relative spec"
                 " path misses, so under one worktree layout the suite stays green while it"
                 " tests nothing.",
    },
}

# The first corpus version that may hold a grouped gate: corpus-v1 was
# published before the first one ran (opensrm-thm6.7).
FIRST_GROUPED_CORPUS = 2

DEFAULT_WORKSPACE = Path(__file__).resolve().parents[2]
SEVERITY_WORDS = ("CRITICAL", "IMPORTANT", "MINOR")


class CorpusError(ValueError):
    """An input this script cannot turn into a corpus entry without guessing.
    ``path``, where given, is the file the refusal is about: structured data
    for a caller acting on that file. main prints only the message, which
    names the same file (see _manifest_name)."""

    def __init__(self, message: str, path: Path | None = None):
        super().__init__(message)
        self.path = path


# Variables that would point a "git -C <repo>" call at another repository.
REPO_LOCATING_VARS = frozenset({"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"})


def git(repo: Path, *args: str, env: dict | None = None, check: bool = True,
        isolated: bool = False) -> str:
    """Run git in ``repo``. ``isolated`` drops every inherited GIT_* variable
    (an inherited GIT_DIR would aim the command at the caller's repo) and the
    caller's config, so what it writes depends on its arguments alone."""
    base = {k: v for k, v in os.environ.items()
            if not (k.startswith("GIT_") if isolated else k in REPO_LOCATING_VARS)}
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True,
        env={**base, **(CLEAN_GIT_ENV if isolated else {}), **(env or {})},
    )
    if check and result.returncode != 0:
        raise CorpusError(f"git {' '.join(args)} in {repo}: {result.stderr.strip()}")
    return result.stdout if result.returncode == 0 else ""


def resolve(repo: Path, rev: str) -> str | None:
    """A full commit SHA, or None if the repo does not hold it (a squash-merged
    branch's commits can be garbage-collected)."""
    out = git(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False)
    return out.strip() or None


# --- the section 6 finding --------------------------------------------------

def normalise_claim(claim: str) -> str:
    """Section 6's normaliser, which r5_findings holds (one implementation)."""
    return r5_findings.normalise_claim(claim)


def fingerprint(lens: str, path: str | None, claim: str) -> str:
    """Section 6's fingerprint; an archived finding may have no path."""
    return r5_findings.fingerprint(lens, path or "", claim)


def schema_lens(lens: str) -> str:
    return lens.replace("-", "_")


def finding(lens: str, severity: str, path: str | None, start: int | None, end: int | None,
            claim: str, **provenance: object) -> dict:
    """One finding in the section 6 schema, plus where it came from. Every
    archived finding is ``asserted``: no evidence was recorded with it."""
    return {
        "lens": schema_lens(lens), "severity": severity, "path": path,
        "start_line": start, "end_line": end if end is not None else start,
        "claim": claim, "evidence": None, "fix": None,
        "fingerprint": fingerprint(schema_lens(lens), path, claim),
        "verification_level": "asserted", "resolves": None, "regression": False, "status": None,
        **provenance,
    }


# --- accepting a model extraction (ruling 3) ---------------------------------

_MARKUP = str.maketrans("", "", "*`\"'“”‘’")
_REPORT_REFS = re.compile(r"(?::~?|(?<=\d)/|\(~?|\bL|\blines?\s+~?)(\d+)(?:\s*[-–]\s*L?(\d+))?", re.I)


def _norm_text(text: str) -> str:
    return " ".join(text.translate(_MARKUP).lower().split())


def report_line_refs(report: str) -> set[int]:
    """Every number the report writes as a line reference."""
    refs: set[int] = set()
    for first, last in _REPORT_REFS.findall(report):
        refs.add(int(first))
        if last:
            refs.add(int(last))
    return refs


def check_extraction(report: str, findings: list) -> list[str]:
    """Why an extraction is not the report's own record, or [] if it is.

    The claim is a near-verbatim quote (at least 90% of it one contiguous span
    of the report, markup and quote marks aside); the path appears in the
    report; a line is one the report gives as a reference, and only with a
    path; the severity is the report's own word."""
    if not isinstance(findings, list):
        return ["not a list"]
    errors, refs, text = [], report_line_refs(report), _norm_text(report)
    for i, f in enumerate(findings):
        if not isinstance(f, dict):
            errors.append(f"{i}: not an object")
            continue
        sev, claim, path = f.get("severity"), f.get("claim") or "", f.get("path")
        if sev not in SEVERITY_WORDS or not re.search(rf"\b{sev}\b", report, re.I):
            errors.append(f"{i}: severity {sev!r} is not the report's word")
        quote = _norm_text(claim)
        match = difflib.SequenceMatcher(None, text, quote, autojunk=False).find_longest_match(
            0, len(text), 0, len(quote))
        if not quote or match.size < 0.9 * len(quote):
            errors.append(f"{i}: claim is not a near-verbatim quote")
        if path is not None and (not isinstance(path, str) or path not in report):
            errors.append(f"{i}: path {path!r} is not in the report")
        for key in ("start_line", "end_line"):
            value = f.get(key)
            if value is not None and (path is None or value not in refs):
                errors.append(f"{i}: {key}={value!r} is not a line reference the report gives")
        if isinstance(f.get("start_line"), int) and isinstance(f.get("end_line"), int) \
                and f["end_line"] < f["start_line"]:
            errors.append(f"{i}: end_line before start_line")
    return errors


def blocking_counts(findings: list) -> tuple[int, int]:
    sev = Counter(f.get("severity") for f in findings)
    return sev["CRITICAL"], sev["IMPORTANT"]


# --- the private archive ----------------------------------------------------

class PrivateArchive:
    """The reviewer reports, extractions and briefs kept outside every repo."""

    def __init__(self, root: Path | None):
        self.root = root
        self.pairings: dict[tuple[str, str, str], dict] = {}
        self.briefs: dict[str, dict] = {}
        if root is None or not (root / "index.json").is_file():
            return
        try:
            index = json.loads((root / "index.json").read_text(encoding="utf-8"))
            for p in index.get("pairings", []):
                for key in ("record", "lens", "findings_received_ts", "sha256", "file"):
                    if not isinstance(p.get(key), str):
                        raise CorpusError(f"{root / 'index.json'}: a pairing has no string {key!r}")
                self.pairings[(p["record"], p["lens"], p["findings_received_ts"])] = p
            brief_index = root / "briefs" / "index.json"
            if brief_index.is_file():
                self.briefs = json.loads(brief_index.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError) as exc:
            raise CorpusError(f"{root}: unreadable private archive index ({exc})") from exc

    def recorded(self, record: str, lens: str, ts: str, counts: Counter) -> tuple[list, dict] | None:
        """The accepted extraction for one review, with its provenance, or None."""
        pairing = self.pairings.get((record, lens, ts))
        if pairing is None or self.root is None:
            return None
        short = pairing["sha256"][:16]
        report_path = self.root / pairing["file"]
        extraction = self.root / "extractions" / f"{short}.json"
        if not report_path.is_file() or not extraction.is_file():
            return None
        raw = report_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != pairing["sha256"]:
            raise CorpusError(f"{report_path}: content does not match its index sha256")
        try:
            report = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CorpusError(f"{report_path}: not UTF-8 ({exc})") from exc
        try:
            found = json.loads(extraction.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None  # an unusable extraction: the review is not recorded
        if check_extraction(report, found):
            return None
        if blocking_counts(found) != (counts["critical"], counts["important"]):
            return None
        return found, {"derived_from": "reviewer_transcript", "extracted_by": "model",
                       "handback_sha256": pairing["sha256"]}

    def brief(self, stem: str) -> str | None:
        if self.root is None or stem not in self.briefs:
            return None
        path = self.root / "briefs" / f"{stem}.md"
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else None
        except UnicodeDecodeError as exc:
            raise CorpusError(f"{path}: not UTF-8 ({exc})") from exc


# --- the archived record ----------------------------------------------------

def blocking_lenses(record: dict) -> set[str]:
    """The lenses that blocked in this record's roster: the four, and in a v1
    record excellence too when it ran as a pass (the roster before 2026-08-28).
    A record that lists clarity under advisory_passes (the roster from
    2026-11-12) did not block on it. A v1 record's own passes list is not used
    as the roster: it names excellence but not provenance."""
    lenses = set(BLOCKING)
    if record.get("version", 1) == 1 and "excellence" in (record.get("passes") or []):
        lenses.add("excellence")
    if "clarity" in (record.get("advisory_passes") or []):
        lenses.discard("clarity")
    return lenses


def lens_blocks(lens: str, blocking: set[str]) -> bool:
    """A roster lens, or a one-off pass that names one ("clarity+edge-cases",
    "delta-clarity", "scoped(correctness+edge)")."""
    return lens in blocking or any(name in lens or name.split("-")[0] in lens for name in blocking)


def reviews(record: dict) -> list[dict]:
    """Every review the record logs (findings_received), in dispatch order, with
    the commit that followed it before the next review or the pass's end: that
    lens's fix for that iteration, if one was made."""
    out: list[dict] = []
    iteration: Counter = Counter()
    pending: dict | None = None
    blocking = blocking_lenses(record)
    for event in record.get("audit_trail") or []:
        kind, lens = event.get("event"), event.get("pass")
        if not isinstance(lens, str):  # placed as r5_baseline places it, or not at all
            lens = r5_baseline.PASSLESS_EVENTS.get((record.get("target_bead"), kind, event.get("ts")))
        if kind == "findings_received" and isinstance(lens, str):
            iteration[lens] += 1
            # "iteration" is this review's ordinal within its lens, which
            # orders rounds; the archive's own iteration number, where it
            # logged one, restarts on a re-run pass and is kept beside it.
            pending = {"lens": lens, "iteration": iteration[lens], "ts": event.get("ts"),
                       "recorded_iteration": event.get("iteration"),
                       # r5_baseline's own reading of a counts value, so the two
                       # scripts can never disagree on one.
                       "counts": r5_baseline._counts(event.get("counts")), "fix_commit": None,
                       "fix_repo": None, "blocking_lens": lens_blocks(lens, blocking)}
            out.append(pending)
        elif kind == "commit_made" and pending is not None:
            # One archive logs a bare commit_made with no sha: it names no
            # fix, and still ends the review's window.
            if isinstance(event.get("sha"), str):
                pending["fix_commit"], pending["fix_repo"] = event["sha"], event.get("repo")
            pending = None
        elif kind in ("pass_started", "pass_completed", "advisory_pass_completed"):
            pending = None  # a commit after the pass ends is not this review's fix
    return out


def raised_blocking_finding(review: dict) -> bool:
    """A review in a blocking lens that raised a CRITICAL or IMPORTANT."""
    return review["blocking_lens"] and review["counts"]["critical"] + review["counts"]["important"] > 0


def severities_complete(row: dict) -> bool:
    """Whether every finding the baseline counts has a logged severity. A v1
    record that logged only totals (``unattributed``), or a lens with findings
    and no findings_received, may hide a blocking finding, so it is never
    clean or recorded. (r5_baseline counts a lens with no findings_received
    as wholly unattributed, so the one test covers both.)"""
    return all(lens["unattributed"] == 0 for lens in row["lenses"].values())


_BULLET = re.compile(r"^\s*(?:[-*]\s*)?(CRITICAL|IMPORTANT)(?:\s+\d+)?\s*(?:[:—-]|\()\s*(.*)$")


def severity_bullets(message: str) -> list[tuple[str, str]]:
    """Each CRITICAL or IMPORTANT bullet of a commit message with its wrapped
    continuation lines, up to a blank line or the next bullet."""
    out: list[tuple[str, list[str]]] = []
    for line in message.splitlines():
        m = _BULLET.match(line)
        if m:
            out.append((m.group(1), [m.group(2).strip()]))
        elif not line.strip() or re.match(r"^\s*[-*]\s", line):
            out.append(("", []))  # a blank line or another bullet ends it
        elif out:
            out[-1][1].append(line.strip())
    return [(sev, " ".join(parts).strip()) for sev, parts in out if sev]


def derive_from_commit(repo: Path, review: dict) -> list[dict] | None:
    """The review's blocking findings from its fix commit, one-to-one, or None.

    One severity bullet per counted CRITICAL and IMPORTANT, each given a path:
    the changed file its text names, else the only file the commit changed.
    Its range is that file's changed lines on the new side."""
    sha = resolve(repo, review["fix_commit"]) if review["fix_commit"] else None
    if sha is None:
        return None
    bullets = severity_bullets(git(repo, "log", "-1", "--format=%B", sha))
    want = (review["counts"]["critical"], review["counts"]["important"])
    got = Counter(sev for sev, _ in bullets)
    if (got["CRITICAL"], got["IMPORTANT"]) != want:
        return None
    changed = [p for p in git(repo, "show", "--format=", "--name-only", sha).split("\n") if p]
    out = []
    for sev, text in bullets:
        named = [p for p in changed if p in text or Path(p).name in text]
        path = named[0] if len(named) == 1 else (changed[0] if len(changed) == 1 else None)
        if path is None or not text:
            return None
        span = changed_span(repo, sha, path)
        out.append(finding(review["lens"], sev, path, *(span or (None, None)), text,
                           derived_from="fix_commit", fix_commit=sha, bullet=text))
    return out


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_span(repo: Path, sha: str, path: str) -> tuple[int, int] | None:
    """First and last new-side line the commit changed in ``path``."""
    lines = []
    for line in git(repo, "show", "--format=", "-U0", sha, "--", path).splitlines():
        if m := _HUNK.match(line):
            start, length = int(m.group(1)), int(m.group(2) or 1)
            if length:
                lines += [start, start + length - 1]
    return (min(lines), max(lines)) if lines else None


# --- entries ----------------------------------------------------------------

def entry_name(stem: str, repo: str, repos: int) -> str:
    """The record's stem as the directory (spec section 6), with the repo
    appended only when one record spans several."""
    return f"opensrm-{stem}" + (f"-{repo}" if repos > 1 else "")


def record_part(stem: str, bead: str) -> str | None:
    """The suffix the record's stem carries after the bead id (a checkpoint,
    or the repo it was named for), or None. Stems write a bead's dots as
    dashes; a stem that starts with neither form is refused."""
    short = bead.removeprefix("opensrm-")
    for form in dict.fromkeys((short, short.replace(".", "-"))):
        if stem == form:
            return None
        if stem.startswith(form + "-"):
            return stem[len(form) + 1:] or None
    raise CorpusError(f"record stem {stem!r} does not start with its bead {bead}")


def build_entry(stem: str, record_file: str, record: dict, row: dict, revs: list[dict], bead_steps: int,
                repo_name: str, repo_state: dict, ranges: dict, classified: Classified,
                workspace: Path, private: PrivateArchive, use_bd: bool,
                escape: dict | None = None) -> dict:
    """One entry's light files, as data, plus the trees its bundle needs.
    ``classified`` is the record's, decided once for all its repos; ``escape``
    is escape_for's entry for this repo."""
    multi = len(ranges) > 1
    repo, base, head, record_head = (repo_state[k] for k in ("path", "base", "head", "record_head"))
    bead = record["target_bead"]
    fidelity, record_rounds, blocking = classified
    rounds = [dict(r, findings=None if r["findings"] is None else
                   [_published(f) for f in r["findings"] if f["_repo"] == repo_name])
              for r in record_rounds] if record_rounds else [_round(r, None) for r in revs]
    cross = [_published(f) for r in (record_rounds or []) for f in (r["findings"] or [])
             if f["_repo"] is None]
    brief, brief_source = choose_brief(stem, bead, repo, private, use_bd)
    meta = {
        "schema_version": SCHEMA_VERSION, "entry": entry_name(stem, repo_name, len(ranges)),
        "bead": bead, "record": stem, "archive": record_file, "record_repos": list(ranges),
        "repo": repo_name, "part": record_part(stem, bead),
        "base": base, "head": head,
        "record_head": record_head if record_head != head else None,
        "synthetic_base": None, "synthetic_head": None,
        "base_tree": git(repo, "rev-parse", f"{base}^{{tree}}").strip() if base else None,
        "tree_sha": git(repo, "rev-parse", f"{head}^{{tree}}").strip() if head else None,
        "unavailable": None if base and head else "base or head is not in the local repo",
        "bundle": None,
        # The archive cannot split a multi-repo record's steps by repo.
        "sequential_steps": None if multi else row["sequential_steps"],
        "record_sequential_steps": row["sequential_steps"],
        "bead_sequential_steps": bead_steps,
        "fidelity": fidelity,
        # Record-level: on a multi-repo sub-entry, the record's total.
        "blocking_findings": blocking,
        "escape": escape is not None, "brief_source": brief_source,
        "roster": {"record_version": record.get("version", 1), "passes": record.get("passes")},
        "lens_order": row["lens_order"],
        "counts": {lens: [dict(r["counts"]) for r in revs if r["lens"] == lens]
                   for lens in dict.fromkeys(r["lens"] for r in revs)},
        # The baseline's per-lens view, which has the totals a v1 record kept
        # when it logged no severities.
        "baseline": {lens: {k: v[k] for k in ("reviews", "fix_rounds", "findings_first_review",
                                              "unattributed", "steps")}
                     for lens, v in row["lenses"].items()},
    }
    recorded = {
        "schema_version": SCHEMA_VERSION, "entry": meta["entry"], "fidelity": fidelity,
        "lens_order": row["lens_order"],
        "iterations": {lens: len(v) for lens, v in meta["counts"].items()},
        "rounds": rounds,
        "cross_repo_findings": cross if multi else [],
        "escaped": [finding(escape["lens"], escape["severity"], escape["path"], escape["start_line"],
                            escape["end_line"], escape["claim"], derived_from="known_escape",
                            at_commit=escape["at_commit"])] if escape else [],
    }
    diff = git(repo, "diff", base, head) if base and head else ""
    return {"meta": meta, "recorded": recorded,
            "brief": mask_workspace(brief, workspace) if brief_source != "none" else None, "diff": diff,
            # Not written: main's corpus-v1 check reads it (opensrm-thm6.7).
            "grouped": row["grouped"]}


def _published(f: dict) -> dict:
    """A finding without the builder's repo tag."""
    return {k: v for k, v in f.items() if k != "_repo"}


def _round(review: dict, findings: list | None) -> dict:
    return {"lens": schema_lens(review["lens"]), "iteration": review["iteration"],
            "recorded_iteration": review["recorded_iteration"],
            "counts": dict(review["counts"]), "findings": findings}


def escape_for(record: dict, repo_name: str) -> tuple[tuple[str, str], dict] | None:
    """The KNOWN_ESCAPES key and entry for a record's gate in one repo, or None.
    A grouped gate's members are tried before its batch bead (opensrm-thm6.7);
    a record whose members and batch both match, or two of whose members do,
    is refused, since one entry carries one escape and picking one would drop
    the other silently. The record's grouped fields were already checked by
    r5_baseline.analyse_record."""
    beads = list(record.get("members") or []) + [record["target_bead"]]
    hits = [((bead, repo_name), KNOWN_ESCAPES[(bead, repo_name)])
            for bead in beads if (bead, repo_name) in KNOWN_ESCAPES]
    if len(hits) > 1:
        raise CorpusError(f"KNOWN_ESCAPES entries {sorted(k for k, _ in hits)} all match one"
                          f" gate's {repo_name} entry; an entry carries one escape")
    return hits[0] if hits else None


def check_escape(repo: Path, head: str | None, escape: dict) -> None:
    """Refuse an escape whose lines are not in the tree the entry carries."""
    text = git(repo, "show", f"{head}:{escape['path']}", check=False) if head else ""
    if not text or len(text.splitlines()) < escape["end_line"]:
        raise CorpusError(f"KNOWN_ESCAPES {escape['path']}:{escape['end_line']} is not in"
                          f" {escape['at_commit']} of {repo.name}")


def tree_paths(repo: Path, head: str) -> set[str]:
    return {p for p in git(repo, "ls-tree", "-r", "--name-only", head).split("\n") if p}


def _strip_relative(path: str) -> str:
    """``path`` without leading "./" and "/" (removed literally, so a leading
    dot such as ".github" stays)."""
    clean = path.strip()
    while clean.startswith(("./", "/")):
        clean = clean[2:] if clean.startswith("./") else clean[1:]
    return clean


def repo_path(path: str | None, files: set[str], repo_name: str) -> tuple[str | None, bool]:
    """A reported path as a path in the head tree, and whether it is one.

    Reviewers write paths as they saw them: repo-relative, prefixed with the
    repo or a worktree directory, absolute, or a bare file name. The path is
    the unique tree path the reported one ends with; failing that, a local
    absolute path is cut to what follows the repo's directory, so the
    finding's ``path`` is never a local one (``reported_path`` is masked by
    mask_workspace). Nothing is chosen between two candidates."""
    if path is None or not _strip_relative(path):
        return None, False  # no path, or one that is only "./" or "/"
    if path in files:
        return path, True
    clean = _strip_relative(path)
    matches = [f for f in files if clean == f or clean.endswith("/" + f) or f.endswith("/" + clean)]
    if len(matches) == 1:
        return matches[0], True
    if path.startswith("/"):
        parts = Path(path).parts
        tail = [i for i, part in enumerate(parts) if part.startswith(repo_name)]
        path = "/".join(parts[tail[-1] + 1:]) if tail else Path(path).name
    return path or None, False


# The end of a path component: a sibling sharing a name prefix ("nthlayer"
# and "nthlayer-common") is a different path.
_PATH_END = r"(?=/|$|[^\w.-])"
# Claude Code's per-user temp root, /private/tmp/claude-<uid>/<project slug>/
# <session id>/...: the slug spells the user's home path and the session id is
# session material, so the match covers the slug and, when present, the
# session id. The slug is the project path with each character that is not a
# letter or digit written "-", so [\w-]+ is exactly one slug.
_SESSION_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_CLAUDE_TMP = re.compile(
    r"(?<![\w.-])"  # a temp root, not a tmp/claude-N inside another path
    r"(?:/private)?/tmp/claude-\d+/[\w-]+"
    # Not _PATH_END: a session id ending a sentence ("<id>.") is still one.
    r"(?:/" + _SESSION_ID + r"(?![\w-]))?")


def mask_workspace(text: str | None, workspace: Path) -> str | None:
    """``text`` with the local workspace's absolute path written ``<workspace>``,
    home ``~`` and Claude Code's temp directories ``<claude-tmp>``.
    Reviewer reports and briefs name files by where they sat on one machine;
    that path says nothing about the code and is not published.

    Where several forms match one path, the first applied wins: the temp
    directory, then the workspace (its longer spelling first, of the resolved
    and the unresolved absolute path), then home. So a workspace under home is
    ``<workspace>``, never ``~/...``, and a spelling that is a prefix of the
    other cannot leave the longer one's tail behind."""
    if text is None:
        return None
    text = _CLAUDE_TMP.sub("<claude-tmp>", text)
    # Absolute forms only: a relative workspace ("..") would match every "..".
    for root in sorted({str(workspace.resolve()), str(workspace.absolute())}, key=len, reverse=True):
        text = re.sub(re.escape(root) + _PATH_END, "<workspace>", text)
    return re.sub(re.escape(str(Path.home())) + _PATH_END, "~", text)


# The two forms of the home directory local_path_leak_forms looks for.
LEAK_FORMS = ("home_path", "home_slug")


def local_path_leaks(entries: list[dict]) -> list[str]:
    """The entries local_path_leak_forms refuses, in order."""
    return list(local_path_leak_forms(entries))


def leak_refusal(leaking: dict[str, list[tuple[str, str]]]) -> CorpusError:
    """main's refusal of local_path_leak_forms' output: how many entries leak
    and, for the first three, which form remained in which file; never the
    home path itself, which is what the refusal keeps out of the corpus."""
    named = "; ".join(f"{entry}: " + ", ".join(f"{form} in {file}" for file, form in forms)
                      for entry, forms in list(leaking.items())[:3])
    return CorpusError(f"{len(leaking)} entries still name the home directory after masking"
                       f" ({named}); extend mask_workspace before publishing")


def local_path_leak_forms(entries: list[dict]) -> dict[str, list[tuple[str, str]]]:
    """The entries whose transcript-derived text (brief, recorded findings)
    still names the home directory, as a path or as the dash-spelled slug
    Claude Code makes of it, after masking: a form mask_workspace does not
    know (a $TMPDIR root, a slug wrapped after the username) is refused here
    rather than published. A plain substring test, so it refuses loudly where
    the mask would respect a path boundary (/Users/robert under /Users/rob);
    a text that escapes its slashes or splits the username is not caught.
    diff.patch is not checked: it is a public repository's own content.

    Each is mapped to the (file, form) pairs that remain: the file ``brief.md`` or
    ``recorded.json``, the form one of LEAK_FORMS (``home_path``, the path;
    ``home_slug``, its dash spelling), so a refusal can say what leaked
    without printing it."""
    home = str(Path.home())
    if home.strip("/") == "":
        return {}  # a home of "/" names nobody, and would match every path
    needles = {"home_path": home, "home_slug": re.sub(r"[^A-Za-z0-9]", "-", home)}  # LEAK_FORMS
    out: dict[str, list[tuple[str, str]]] = {}
    for e in entries:
        texts = (("brief.md", e["brief"] or ""), ("recorded.json", json.dumps(e["recorded"], ensure_ascii=False)))
        forms = [(file, form) for file, text in texts for form, needle in needles.items() if needle in text]
        if forms:
            out[e["meta"]["entry"]] = forms
    return out


class Classified(NamedTuple):
    """A record's fidelity, its rounds (findings tagged ``_repo``) or None,
    and its blocking-finding count (None when the archive's severities are
    incomplete)."""
    fidelity: str
    rounds: list | None
    blocking_findings: int | None


def classify_record(record_file: str, revs: list[dict], row: dict, private: PrivateArchive,
                    repos: dict[str, dict], workspace: Path) -> Classified:
    """The record's (fidelity, rounds, blocking_findings), decided once for all
    its repos. ``recorded`` when every blocking review's extraction is accepted,
    else ``derived`` when every one derives from its fix commit, else
    ``counts_only``. Only CRITICAL and IMPORTANT findings are kept, each tagged
    ``_repo``: the repo whose head tree holds its path, the record's only repo,
    or None (cross-repo) when no single repo does."""
    if not severities_complete(row):
        return Classified("counts_only", None, None)  # severities unknown: blocking count too
    blocking = sum(r["counts"]["critical"] + r["counts"]["important"]
                   for r in revs if r["blocking_lens"])
    if not blocking:
        return Classified("counts_only", None, 0)  # clean; no extraction was made of a clean review
    files = {name: tree_paths(st["path"], st["head"]) if st["head"] else set()
             for name, st in repos.items()}
    recorded = _recorded_rounds(record_file, revs, private, repos, files, workspace)
    if recorded is not None:
        return Classified("recorded", recorded, blocking)
    derived = _derived_rounds(revs, repos)
    if derived is not None:
        return Classified("derived", derived, blocking)
    return Classified("counts_only", None, blocking)


def _fix_repo(review: dict, repos: dict[str, dict]) -> str | None:
    """The repo a review's fix commit was made in: the record's repo the
    archive logged, else the one record repo that holds the commit, else
    unknown. A logged repo outside the record is not taken on trust."""
    if review["fix_repo"] in repos:
        return review["fix_repo"]
    if not review["fix_commit"]:
        return None
    holders = [name for name, st in repos.items()
               if st["path"].is_dir() and resolve(st["path"], review["fix_commit"])]
    return holders[0] if len(holders) == 1 else None


def workspace_layout(root: Path) -> Workspace:
    """One Workspace per workspace root for the run: it lists the directories
    and caches their git common dirs, which are fixed while the corpus builds."""
    key = str(root.resolve())
    if key not in _LAYOUTS:
        _LAYOUTS[key] = Workspace(root)
    return _LAYOUTS[key]


_LAYOUTS: dict[str, Workspace] = {}  # cleared by build(): one per run


class Workspace:
    """The workspace's top-level directories, and which record repo each one
    is (the repo itself, or a worktree of it sharing its git common dir)."""

    def __init__(self, root: Path | None):
        self.root = root.resolve() if root else None
        self.dirs = {p.name for p in self.root.iterdir() if p.is_dir()} if self.root and self.root.is_dir() else set()
        self._common: dict[str, str | None] = {}

    def common_dir(self, name: str) -> str | None:
        if name not in self._common:
            path = self.root / name if self.root else None
            out = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False) \
                if path and path.is_dir() else ""
            self._common[name] = out.strip() or None
        return self._common[name]

    def repo_of(self, name: str, repos: dict[str, dict]) -> str | None:
        """The record repo a workspace directory is, or None if it is none
        of them (another member, a non-repo directory)."""
        if name in repos:
            return name
        mine = self.common_dir(name)
        hits = [n for n in repos if mine and self.common_dir(n) == mine]
        return hits[0] if len(hits) == 1 else None


def assign(path: str | None, repos: dict[str, dict], files: dict[str, set],
           workspace: Workspace | None = None) -> tuple[str | None, str | None, bool]:
    """(repo, tree path, in_tree) for a reported path: the record's only repo,
    or the one repo it can be placed in; (None, path, False) otherwise.

    For a multi-repo record, in this order: a path exactly in one repo's head
    tree (when every record repo has a tree); then the path's FIRST part that
    is a top-level workspace directory decides (the part right after the
    workspace's own name when the path carries it, else the first part): a
    record repo or a worktree of one is that repo, whether or not the rest is
    in its tree, and anything else is cross-repo, never guessed into a record
    repo. The first, because a repo may hold a directory named like another
    workspace directory (nthlayer's .claude/, generate's examples/opensrm/).
    Then, for a path naming no workspace directory, one unique suffix match.
    (Settled by Rob, 2026-11-09, after the edge-cases pass's fourth review.)"""
    if len(repos) == 1:
        (name,) = repos
        tree_path, in_tree = repo_path(path, files[name], name)
        return name, tree_path, in_tree
    clean = _strip_relative(path) if path is not None else ""
    if not clean:
        return None, None, False
    # With a record repo's tree missing, neither an exact nor a suffix hit
    # in a present one is safe: it could be the absent repo's file.
    tree_missing = any(not st["head"] for st in repos.values())
    exact = [name for name in repos if clean in files[name]]
    if len(exact) == 1 and not tree_missing:
        return exact[0], clean, True
    # "x/../y" is y; a leading ".." (a sibling of the reviewer's repo) stays.
    parts = posixpath.normpath(clean).split("/")
    known = (workspace.dirs if workspace else set()) | set(repos)
    root_name = workspace.root.name if workspace and workspace.root else None
    # The one part that can name a workspace directory: the one after the
    # workspace's own name, else the first.
    i = parts.index(root_name) + 1 if root_name in parts[:-1] else 0
    while i < len(parts) - 1 and parts[i] == "..":
        i += 1  # "../x/...": a sibling of the repo the reviewer stood in
    if parts[i] in known:
        name = workspace.repo_of(parts[i], repos) if workspace else (parts[i] if parts[i] in repos else None)
        rest = "/".join(parts[i + 1:])
        if name is None:  # another member, or a workspace directory that is no record repo
            return None, repo_path(path, set(), next(iter(repos)))[0], False
        tree_path, in_tree = repo_path(rest, files[name], name) if rest else (None, False)
        return name, tree_path, in_tree
    if tree_missing:
        return None, repo_path(path, set(), next(iter(repos)))[0], False
    hits = []
    for name in repos:
        tree_path, in_tree = repo_path(path, files[name], name)
        if in_tree:
            hits.append((name, tree_path))
    if len(hits) == 1:
        return hits[0][0], hits[0][1], True
    # No single repo: the path normalised as repo_path would (with no tree to
    # match, so a local absolute path is still cut).
    return None, repo_path(path, set(), next(iter(repos)))[0], False


def _recorded_rounds(record_file, revs, private, repos, files, workspace) -> list | None:
    out = []
    layout = workspace_layout(workspace)
    for r in revs:
        if not raised_blocking_finding(r):
            out.append(_round(r, None))
            continue
        got = private.recorded(record_file, r["lens"], r["ts"], r["counts"])
        if got is None:  # no accepted extraction: the record cannot be recorded
            return None
        found, prov = got
        fix_repo = _fix_repo(r, repos)
        fix = resolve(repos[fix_repo]["path"], r["fix_commit"]) \
            if r["fix_commit"] and fix_repo and repos[fix_repo]["path"].is_dir() else None
        kept = []
        for f in found:
            if f["severity"] not in ("CRITICAL", "IMPORTANT"):
                continue  # the corpus carries the gate's blocking findings
            repo_name, path, in_tree = assign(f.get("path"), repos, files, layout)
            kept.append(dict(finding(r["lens"], f["severity"], path, f.get("start_line"), f.get("end_line"),
                                     mask_workspace(f["claim"], workspace), **prov, fix_commit=fix,
                                     reported_path=mask_workspace(f.get("path"), workspace),
                                     path_in_tree=in_tree), _repo=repo_name))
        out.append(_round(r, kept))
    return out


def _derived_rounds(revs, repos) -> list | None:
    out = []
    for r in revs:
        if not raised_blocking_finding(r):
            out.append(_round(r, None))
            continue
        name = _fix_repo(r, repos)
        repo = repos[name]["path"] if name else None
        found = derive_from_commit(repo, r) if repo and repo.is_dir() else None
        if found is None:
            return None
        out.append(_round(r, [dict(f, _repo=name) for f in found]))
    return out


def choose_brief(stem: str, bead: str | None, repo: Path, private: PrivateArchive,
                 use_bd: bool) -> tuple[str, str]:
    """What the reviewers were given, by BRIEF_SOURCES order."""
    text = private.brief(stem)
    if text:
        return text, "reviewer_prompt"
    if use_bd and bead:
        desc = bead_description(bead, repo.parent / "opensrm")
        if desc:
            return desc, "bead"
    if bead and repo.is_dir():
        plans = sorted(p for p in (repo / "docs" / "superpowers" / "plans").glob("*.md")
                       if bead in p.read_text(encoding="utf-8", errors="replace"))
        if plans:
            return plans[0].read_text(encoding="utf-8"), "plan_doc"
    return "", "none"


def bead_description(bead: str, beads_repo: Path) -> str | None:
    """The bead's title, description and acceptance criteria, or None when bd
    has no such bead. Any other failure is refused: falling back to a lesser
    brief would make the corpus depend on the machine and the moment."""
    if shutil.which("bd") is None or not beads_repo.is_dir():
        raise CorpusError(f"bd or the beads checkout {beads_repo} is missing: pass --no-bd")
    try:
        result = subprocess.run(["bd", "show", bead, "--json"], cwd=beads_repo,
                                capture_output=True, text=True, timeout=BD_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        # Falling back to a lesser brief would make the corpus depend on
        # whether a Dolt lock happened to be held: refuse instead.
        raise CorpusError(f"bd show {bead} timed out after {BD_TIMEOUT_S}s (a held Dolt"
                          " lock?): retry, or pass --no-bd") from exc
    if result.returncode != 0:
        if "no issue found" in (result.stderr + result.stdout).lower():
            return None  # bd answered: there is no such bead
        raise CorpusError(f"bd show {bead} failed ({result.stderr.strip()[:200]}): retry, or pass --no-bd")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise CorpusError(f"bd show {bead} printed no JSON: retry, or pass --no-bd") from exc
    item = data[0] if isinstance(data, list) and data else data
    if not isinstance(item, dict) or "error" in item or not (item.get("title") or item.get("description")):
        raise CorpusError(f"bd show {bead} returned no bead (got {str(data)[:80]}): retry, or pass --no-bd")
    parts = [f"# {item.get('id', bead)}: {item.get('title', '')}", item.get("description") or ""]
    if item.get("acceptance_criteria"):
        parts += ["## Acceptance", item["acceptance_criteria"]]
    return "\n\n".join(p for p in parts if p).strip() + "\n"


# --- bundles ----------------------------------------------------------------

# Bundle bytes depend on pack settings, so the bundle is made with none of the
# caller's git config and with every setting that shapes the pack pinned; the
# git version is recorded beside the sha256.
PACK_CONFIG = ("-c", "pack.threads=1", "-c", "pack.window=10", "-c", "pack.depth=50",
               "-c", "pack.compression=9", "-c", "core.compression=9")
CLEAN_GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "0",
                 "GIT_CONFIG_PARAMETERS": ""}


def previous_assets(out: Path) -> tuple[set[str], dict]:
    """The bundles a previous run's bundles.json lists in ``out``, and that
    manifest ({} when there is none). Refuses an --bundles holding any other
    *.bundle, rather than overwrite or delete a file this script did not write
    (as --out refuses foreign entries)."""
    if not out.exists():
        return set(), {}
    if not out.is_dir():
        raise CorpusError(f"--bundles {out} is not a directory")
    manifest = out / "bundles.json"
    prior: dict = {}
    listed: set = set()
    if manifest.is_file():
        try:
            prior = json.loads(manifest.read_text(encoding="utf-8"))
            listed = {b["asset"] for b in prior["bundles"]}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
            raise CorpusError(f"{manifest}: unreadable ({exc}); choose another --bundles", manifest) from exc
    # Only plain bundle names: a listed "../x" or absolute path would be
    # deleted outside --bundles.
    bad = sorted(str(a) for a in listed if not isinstance(a, str) or Path(a).name != a or not a.endswith(".bundle"))
    if bad:
        raise CorpusError(f"{manifest} lists assets that are not plain bundle names: {bad[:3]}")
    foreign = sorted(p.name for p in out.glob("*.bundle") if p.name not in listed)
    if foreign:
        raise CorpusError(f"{out} holds bundles bundles.json does not list: {foreign[:3]} (an earlier run"
                          " interrupted before writing bundles.json leaves these); choose another --bundles,"
                          " or remove them if they are that run's")
    return listed, prior


def check_release_tag(tag: str) -> int:
    """N, when ``tag`` is corpus-v<N> with N a positive integer and no leading zero."""
    number = tag[len(TAG_PREFIX):] if isinstance(tag, str) else ""
    if not (number and tag.startswith(TAG_PREFIX) and number.isdigit() and number.isascii() and number[0] != "0"):
        raise CorpusError(f"--release-tag {tag!r} is not {TAG_PREFIX}<N> (CLAUDE.md rule 4)")
    return int(number)


def write_bundles(entries: list[dict], workspace: Path, out: Path, release_tag: str,
                  published: dict | None = None, published_path: Path | None = None) -> None:
    """One bundle per repo: each entry's base and head trees as a synthetic
    two-commit history under refs/r5/<entry>/{base,head}, and bundles.json,
    the manifest write_entries copies beside the entries. Fills each meta's
    ``bundle`` and synthetic commits. The bundles are built in a staging
    directory and moved into ``out`` only once they agree with every manifest
    known for ``release_tag``: the one in ``out`` and ``published``, the one
    beside the entries (which, unlike --bundles, is committed and so outlives
    a temporary build directory, and is read from ``published_path``). A
    published release is never edited; a refusal names the manifest that
    refused it, as the CorpusError's ``path``."""
    check_release_tag(release_tag)
    previous, prior = previous_assets(out)  # refuses a foreign --bundles before writing anything
    out.mkdir(parents=True, exist_ok=True)
    for leftover in out.glob(STAGING_PREFIX + "*"):  # a killed run's; ours by name
        shutil.rmtree(leftover, ignore_errors=True)
    priors = [(path, m) for path, m in ((out / "bundles.json", prior), (published_path, published or {})) if m]
    for path, known in priors:  # before minutes of packing, not after
        try:
            known_n = check_release_tag(known.get("release_tag"))
        except CorpusError:
            raise CorpusError(f"{_manifest_name(path)} names no {TAG_PREFIX}<N> release tag"
                              f" ({known.get('release_tag')!r}); choose another directory", path) from None
        # A known manifest at a later N means this tag is published and behind
        # it: an old command replayed, not a new version.
        if known_n > check_release_tag(release_tag):
            raise CorpusError(f"{_manifest_name(path)} already names {known['release_tag']}, later than"
                              f" {release_tag}; a published release is never rebuilt, so give a new --release-tag",
                              path)
    with tempfile.TemporaryDirectory(dir=out, prefix=STAGING_PREFIX) as staging:
        _write_bundles(entries, workspace, out, Path(staging), release_tag, previous, priors)


def _manifest_name(path: Path | None) -> str:
    """A known manifest as a refusal names it: its path, or, for one passed
    without its path, the --out it came from."""
    return str(path) if path is not None else "the manifest in --out"


def _write_bundles(entries: list[dict], workspace: Path, out: Path, staging: Path, release_tag: str,
                   previous: set[str], priors: list[tuple[Path | None, dict]]) -> None:
    manifest: list[dict] = []
    by_repo: dict[str, list[dict]] = {}
    for e in entries:
        if e["meta"]["base_tree"] and e["meta"]["tree_sha"]:
            by_repo.setdefault(e["meta"]["repo"], []).append(e)
    for repo_name, group in sorted(by_repo.items()):
        source = (workspace / repo_name).resolve()
        objects = git(source, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            git(scratch, "init", "-q", "--bare", isolated=True)
            (scratch / "objects" / "info").mkdir(parents=True, exist_ok=True)
            (scratch / "objects" / "info" / "alternates").write_text(f"{objects}/objects\n")
            for e in group:
                meta = e["meta"]
                base_commit = git(scratch, "commit-tree", meta["base_tree"], "-m",
                                  f"{meta['entry']} base {meta['base']}", env=SYNTHETIC_ENV,
                                  isolated=True).strip()
                head_commit = git(scratch, "commit-tree", meta["tree_sha"], "-p", base_commit, "-m",
                                  f"{meta['entry']} head {meta['head']}", env=SYNTHETIC_ENV,
                                  isolated=True).strip()
                git(scratch, "update-ref", f"refs/r5/{meta['entry']}/base", base_commit, isolated=True)
                git(scratch, "update-ref", f"refs/r5/{meta['entry']}/head", head_commit, isolated=True)
                meta["synthetic_base"], meta["synthetic_head"] = base_commit, head_commit
                meta["bundle"] = {"repo": repo_name}
            target = staging / f"{repo_name}.bundle"
            # One pack thread: a threaded delta search orders objects
            # differently run to run, and the published sha256 must hold.
            git(scratch, *PACK_CONFIG, "bundle", "create", "-q", str(target.resolve()), "--all",
                isolated=True)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        for e in group:
            e["meta"]["bundle"]["sha256"] = digest
        manifest.append({"repo": repo_name, "asset": target.name, "sha256": digest,
                         "size": target.stat().st_size, "release_tag": release_tag,
                         "url": BUNDLE_URL.format(tag=release_tag, name=target.name),
                         "git_version": git(source, "--version").strip()})
    now = {b["asset"]: b["sha256"] for b in manifest}
    for path, prior in priors:
        if prior.get("release_tag") != release_tag:
            continue
        was = {b.get("asset"): b.get("sha256") for b in prior.get("bundles", [])}
        if was != now:
            changed = sorted(a for a in set(was) | set(now) if was.get(a) != now.get(a))
            raise CorpusError(f"{_manifest_name(path)} already names {release_tag} with other bundles"
                              f" ({changed[:3]}); a release is never edited, so give a changed corpus a new"
                              " --release-tag (or, if an interrupted run left --bundles half-written, remove it"
                              " and rebuild)", path)
    for staged in staging.glob("*.bundle"):
        os.replace(staged, out / staged.name)
    listed = {b["asset"] for b in manifest}
    for stale in previous - listed:
        (out / stale).unlink(missing_ok=True)  # a repo no longer in the corpus
    # The bundles themselves are release assets; the harness reads this manifest
    # from beside the entries, never from the front door's git content.
    (out / "bundles.json").write_text(json.dumps(
        {"schema_version": SCHEMA_VERSION, "repository": CORPUS_REPO, "release_tag": release_tag,
         "bundles": manifest}, indent=1) + "\n", encoding="utf-8")


# --- the corpus -------------------------------------------------------------

def repo_state(repo: Path, rng: dict, escape: dict | None) -> dict:
    """A record's base and head in one repo, resolved. An escape whose code
    came in during the gate's own fix loop (oh27) moves the head to the
    escape's tree, or replay could not reach it."""
    base, head = (resolve(repo, rng.get("base") or ""), resolve(repo, rng.get("head") or "")) \
        if repo.is_dir() else (None, None)
    record_head = head
    if escape and repo.is_dir():
        head = resolve(repo, escape["at_commit"])
        check_escape(repo, head, escape)
    return {"path": repo, "base": base, "head": head, "record_head": record_head}


def build(archive_dir: Path, workspace: Path, private: PrivateArchive, use_bd: bool) -> list[dict]:
    _LAYOUTS.clear()  # the workspace's layout is read afresh for each build
    records = r5_baseline.load_records(archive_dir)
    for name, record in records:
        # Before bead_steps, which keys and sorts on it.
        if not isinstance(record, dict) or not isinstance(record.get("target_bead"), str):
            raise CorpusError(f"{name}: has no target_bead")
    rows = {name: dict(r5_baseline.analyse_record(data), file=name) for name, data in records}
    beads = r5_baseline.bead_steps(list(rows.values()))
    counted = {r["file"] for r in r5_baseline.baseline_rows(list(rows.values()))}
    entries = []
    matched: set[tuple[str, str]] = set()  # KNOWN_ESCAPES keys an entry took
    for name, record in records:
        if name not in counted:
            continue
        stem = name.removeprefix("r5-state-").removesuffix("-completed.json")
        ranges = record.get("diff_range")
        if not isinstance(ranges, dict) or not ranges:
            raise CorpusError(f"{name}: no diff_range")
        escapes = {repo_name: escape_for(record, repo_name) for repo_name in ranges}
        matched.update(hit[0] for hit in escapes.values() if hit)
        repos = {repo_name: repo_state(workspace / repo_name, rng, escapes[repo_name] and escapes[repo_name][1])
                 for repo_name, rng in ranges.items()}
        revs = reviews(record)
        classified = classify_record(name, revs, rows[name], private, repos, workspace)
        bead_total = beads[record["target_bead"]]["sequential_steps"]
        for repo_name in ranges:
            entries.append(build_entry(stem, name, record, rows[name], revs, bead_total, repo_name,
                                       repos[repo_name], ranges, classified, workspace, private, use_bd,
                                       escapes[repo_name] and escapes[repo_name][1]))
    names = Counter(e["meta"]["entry"] for e in entries)
    clashes = sorted(n for n, k in names.items() if k > 1)
    if clashes:
        # A multi-repo record's sub-entry can share a name with a single-repo
        # record whose stem ends in that repo's name; one would overwrite
        # the other's files and bundle refs.
        raise CorpusError(f"entry names {clashes[:3]} come from more than one record")
    missing = sorted(set(KNOWN_ESCAPES) - matched)
    if missing:
        raise CorpusError(f"KNOWN_ESCAPES entries {missing} match no corpus entry")
    return entries


def is_corpus_entry(path: Path) -> bool:
    """A directory this script wrote: its meta.json names it as an entry."""
    try:
        meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(meta, dict) and "schema_version" in meta and meta.get("entry") == path.name


def previous_entries(out: Path) -> list[Path]:
    """The entries a previous run left in ``out``, to be replaced. Refuses an
    --out holding any other opensrm-* name (the private archive and sibling
    worktrees share that prefix; a file or symlink is never one of ours)
    rather than delete it."""
    if not out.exists():
        return []
    if not out.is_dir():
        raise CorpusError(f"--out {out} is not a directory")
    names = sorted(out.glob("opensrm-*"))
    strangers = [p.name for p in names
                 if p.is_symlink() or not p.is_dir() or not is_corpus_entry(p)]
    if strangers:
        raise CorpusError(f"{out} holds opensrm-* names that are not corpus entries:"
                          f" {strangers[:3]}; choose another --out")
    return names


# --bundles and --out must differ, since the manifest is copied from one to the
# other. main refuses that before writing anything, but it can only compare
# directories that exist; two spellings of one directory that did not exist
# before this run (./c and ./C on a case-insensitive disk) surface in write_entries.
SAME_DIRECTORY = "--bundles and --out are the same directory; give the bundles their own"


def previous_manifest(out: Path) -> dict:
    """The bundles.json in --out ({} when there is none). Refuses one this
    script did not write, since every run replaces or removes it."""
    manifest = out / "bundles.json"
    if manifest.is_symlink() or (manifest.exists() and not manifest.is_file()):
        raise CorpusError(f"{manifest} is not a manifest this script wrote; choose another --out")
    if manifest.is_file():
        try:
            found = json.loads(manifest.read_text(encoding="utf-8"))
            ours = (found.get("repository") == CORPUS_REPO and isinstance(found.get("bundles"), list)
                    and all(isinstance(b, dict) for b in found["bundles"]))
            check_release_tag(found.get("release_tag", ""))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError, CorpusError):
            ours = False
        if not ours:
            raise CorpusError(f"{manifest} is not a manifest this script wrote; choose another --out")
        return found
    return {}


def write_entries(entries: list[dict], out: Path, bundles: Path | None = None) -> None:
    """Write every entry, replacing the entries a previous run left, and with
    --bundles the manifest beside them (spec section 6: bundles.json in
    fixtures/r5-replay/, so the harness needs only that directory and the
    release). Without --bundles there is no manifest; main refuses that
    run when --out already holds one."""
    olds = previous_entries(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "bundles.json"
    if bundles is not None:  # before any entry is removed, so a refusal here loses nothing
        try:
            shutil.copyfile(bundles / "bundles.json", manifest)
        except shutil.SameFileError:  # see SAME_DIRECTORY
            raise CorpusError(SAME_DIRECTORY) from None
    for old in olds:
        shutil.rmtree(old)
    for e in entries:
        target = out / e["meta"]["entry"]
        target.mkdir(parents=True, exist_ok=True)
        for file, text in (("meta.json", json.dumps(e["meta"], indent=1) + "\n"),
                           ("recorded.json", json.dumps(e["recorded"], indent=1) + "\n"),
                           ("brief.md", e["brief"]), ("diff.patch", e["diff"])):
            if text is not None:  # no brief.md when brief_source is none
                (target / file).write_text(text, encoding="utf-8")


def summary(entries: list[dict], bundles: Path | None = None) -> dict:
    """What bead 2 reports: entry and bead counts per fidelity, clean entries,
    the located (recorded or derived) findings' locations, brief_source counts and bundle sizes."""
    metas = [e["meta"] for e in entries]
    # Findings with a source (recorded or derived): their locations are what
    # the replay can match on.
    located = [f for e in entries if e["meta"]["fidelity"] != "counts_only"
               for r in e["recorded"]["rounds"] for f in (r["findings"] or [])]
    manifest = json.loads((bundles / "bundles.json").read_text(encoding="utf-8")) \
        if bundles and (bundles / "bundles.json").is_file() else None
    return {
        "entries": len(metas),
        "beads": len({m["bead"] for m in metas}),
        "fidelity": {f: {"entries": sum(m["fidelity"] == f for m in metas),
                         "beads": len({m["bead"] for m in metas if m["fidelity"] == f})}
                     for f in FIDELITIES},
        "clean_entries": sum(m["blocking_findings"] == 0 for m in metas),
        "blocking_findings_unknown": sum(m["blocking_findings"] is None for m in metas),
        "located_findings": {"total": len(located),
                             "no_path": sum(f["path"] is None for f in located),
                             "no_range": sum(f["start_line"] is None for f in located),
                             "path_not_in_tree": sum(f["path"] is not None and not f.get("path_in_tree", True)
                                                     for f in located),
                             # Listed in every sub-entry of its record: count each once.
                             "cross_repo": len({(e["meta"]["archive"], f["fingerprint"]) for e in entries
                                                for f in e["recorded"]["cross_repo_findings"]})},
        "brief_source": {s: sum(m["brief_source"] == s for m in metas) for s in BRIEF_SOURCES},
        "bundles": {b["repo"]: b["size"] for b in manifest["bundles"]} if manifest else None,
        "unavailable": sorted(m["entry"] for m in metas if m["unavailable"]),
        "reviewer_prompts": sorted(m["entry"] for m in metas if m["brief_source"] == "reviewer_prompt"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bundles", type=Path)
    parser.add_argument("--release-tag", help="with --bundles: the corpus-v<N> release they go to")
    parser.add_argument("--archive-dir", type=Path, default=r5_baseline.DEFAULT_ARCHIVE_DIR)
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--private-dir", type=Path)
    parser.add_argument("--no-bd", action="store_true", help="skip bead descriptions as a brief source")
    args = parser.parse_args(argv)
    private_dir = args.private_dir or args.archive_dir / "r5-handbacks"
    try:
        # The arguments' own pairing first: it needs no build.
        if args.release_tag is not None and not args.bundles:
            raise CorpusError("--release-tag names the release --bundles go to; give --bundles too")
        if args.bundles:
            if args.release_tag is None:  # check_release_tag would refuse too; this says why
                raise CorpusError("--bundles needs --release-tag corpus-v<N>, the release the bundles go to")
            corpus_version = check_release_tag(args.release_tag)
        entries = build(args.archive_dir, args.workspace,
                        PrivateArchive(private_dir if private_dir.is_dir() else None), not args.no_bd)
        grouped = sorted(e["meta"]["entry"] for e in entries if e["grouped"])
        if args.bundles and grouped and corpus_version < FIRST_GROUPED_CORPUS:
            raise CorpusError(f"{args.release_tag} is frozen and holds no grouped gate, but {grouped[:3]}"
                              f" would enter it; build {TAG_PREFIX}{FIRST_GROUPED_CORPUS} or later")
        # Every refusal main can make comes before the first write; SAME_DIRECTORY
        # names the one it cannot.
        leaking = local_path_leak_forms(entries)
        if leaking:
            raise leak_refusal(leaking)
        previous_entries(args.out)  # a foreign --out
        published = previous_manifest(args.out)  # or a foreign manifest in it
        if published and not args.bundles:
            # It is the committed record of a published release, and the only
            # one a fresh --bundles is checked against; never drop it quietly.
            raise CorpusError(f"{args.out / 'bundles.json'} records {published['release_tag']}; rebuild with"
                              " --bundles and --release-tag, or remove it yourself if that is intended")
        if args.bundles:
            previous_assets(args.bundles)  # a foreign --bundles
            if args.bundles.resolve() == args.out.resolve() or (
                    args.bundles.is_dir() and args.out.is_dir() and os.path.samefile(args.bundles, args.out)):
                raise CorpusError(SAME_DIRECTORY)
            write_bundles(entries, args.workspace, args.bundles, args.release_tag, published,
                          args.out / "bundles.json")
        write_entries(entries, args.out, args.bundles)
    except (CorpusError, r5_baseline.RecordError) as exc:
        print(f"r5-corpus: {exc}", file=sys.stderr)
        return 2
    json.dump(summary(entries, args.bundles), sys.stdout, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
