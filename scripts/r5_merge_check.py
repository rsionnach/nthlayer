#!/usr/bin/env python3
"""The PR merge check: a bead's PR merges only on its gate's verdict [opensrm-6kqs.6, R5-R49].

Bead 6 in section 3 of
docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md: "the PR merge
check" applies section 6's verdict check, which passes when ``verdict.state``
is CLEAN and the tree checked equals ``verdict.tree_sha``. Gate records are
private and local, so the check cannot run in a public repo's CI; it runs as a
Claude Code PreToolUse hook on the Bash tool, before ``gh pr merge`` does.

    r5_merge_check.py hook --root <ecosystem root>     PreToolUse payload on stdin
    r5_merge_check.py pr --root <root> -R <owner/repo> <number>

Exit 0: allowed (not a merge, an exempt PR, or a CLEAN verdict for the PR
head's tree). Exit 2: refused, the reason on stderr (the hook protocol shows
it to the session). Exit 1 (``pr`` only): usage. The hook never exits 1: a
merge it cannot judge is refused, since a guard that fails open is the
merge-before-gate it exists to stop. The owner can still merge by hand.

What it does, for each ``gh pr merge`` in the command (read by the shared
scanner ``shell_scan.py``, opensrm-o930, which ``r5_state.py``'s hook reads
with too: a quoted string that mentions one is not one; ``&&``, ``;``, ``|``,
parentheses and newlines separate commands; a substitution's body is a
command, quoted or not; comments, heredoc bodies and redirections are not
arguments, opensrm-6kqs.18; a command that will not parse is refused only
when it holds the words gh, pr, merge in a row). It guards against a merge made by mistake, not one made
on purpose: a merge quoted inside ``bash -c '...'``, or one that does not go
through ``gh pr merge`` (``gh api``, the web UI), is not seen.

1. The PR must be named, by number with ``-R``/``--repo <owner/repo>``, or by
   its URL. A bare ``gh pr merge`` resolves against whatever directory the
   shell happens to be in, which the hook cannot see: refused, naming the fix.
2. ``gh pr view`` gives the head commit, head branch, changed files and
   commit subjects. Exempt, and allowed without a record:
   - doc-only: every changed file is a doc (``is_doc``): it ends ``.md``,
     ``.rst`` or ``.txt``, or it is a static asset (``.html``, ``.svg``,
     ``.png``, ``.jpg``, ``.gif``, ``.webp``, ``.woff2``) under ``docs-site/``, the
     MkDocs ``docs_dir`` published verbatim to GitHub Pages (opensrm-73q8).
     Doc-only PRs skip R5 and merge on green CI. Every renamed file's
     previous path must be a doc too (``gh api .../pulls/<n>/files``); a PR
     whose file list is
     truncated (``changedFiles`` above the files returned) is not doc-only;
   - a release-please PR (head branch ``release-please--``) or a dependabot
     PR (``dependabot/``): neither carries a bead, and neither is gated;
   - a lock refresh (opensrm-hecqw; ``consumer-lock-refresh.md``): GitHub
     lists exactly one changed file, ``uv.lock`` at the repository root, with
     status ``modified``. Judged by its files, never by its branch: a fix
     pushed to the same branch needs a gate. For the same reason this
     exemption alone must be bound to the head judged (6 below).
3. Otherwise the beads are the ``opensrm-<id>`` names in the commit subjects
   (bodies cite other beads freely). A subject GitHub cut with "\u2026" is
   rejoined with the rest it puts at the start of the body (``subject_of``).
   None: refused.
4. Each bead's archive is ``<root>/.claude/r5-state-<id>-completed.json`` or
   ``r5-state-<id>-<name>-completed.json``, or that name numbered from 2,
   ``-<name>-2`` (r5-supervise's Final step 3a; opensrm-m57x;
   ``<id>`` with or without its dots as hyphens). An archive counts only if
   its record's ``repo`` is the PR's repository name: a bead gated in
   another repo says nothing about this PR's tree. The repo part of the
   second name is whatever the gate gave it (``-common``, ``-frontdoor``), so
   every ``r5-state-<id>-*-completed.json`` is read and filtered by its
   record's ``target_bead`` and ``repo``. An epic task has no
   archive: epic-executor writes a bare ``verdict.json`` in each stage-2 run
   directory, ``<root>/.claude/r5-reports/<id>/epic-<ts>/``, and each counts
   (a bare verdict names no repo; its tree is what is checked).
5. The PR head's tree comes from GitHub (``gh api
   repos/<owner>/<repo>/commits/<sha>``, ``commit.tree.sha``), so no local
   checkout needs the commit.
6. A gated merge, or a lock refresh's, must be bound to the head judged: ``--match-head-commit
   <head>`` with exactly that SHA, and no ``--auto`` (which merges whatever
   head the PR has later, unseen). Otherwise a push between this check and
   the merge would merge an unjudged tree.
7. Allowed only when EVERY bead in the subjects has an archive (whose record
   names that bead) that passes ``r5_record.check`` for that tree: one gated
   bead never vouches for another's commits (opensrm-thm6.2). Or, for a
   grouped gate (opensrm-thm6.4; ``docs/superpowers/decisions/grouped-gate.md``
   item 8), when ONE archive whose record lists ``members`` covers them all:
   every bead in the subjects is the batch bead, a member or a dropped member,
   the record names this repo, and it passes the check for that tree. Batch
   archives are found by scanning every ``r5-state-*-completed.json`` for a
   ``batch_declared`` event, since a gate with no findings makes no commit
   that names its batch. A per-bead verdict and a batch verdict never combine.
   Otherwise refused, naming the beads not gated for this tree, each of their
   archives' reasons, and why each batch that names one of them does not
   cover the PR.
8. ``r5_record`` here is main's, never the PR's. When main's builder refuses
   a record (``record_refused``) and the PR changes ``READERS`` (or may: its
   file list is truncated), the record
   is probably in the PR's new format: still refused, but the message names
   that case and the owner's hand-merge (opensrm-pu5l; docs/r5-gate.md).

9. A verdict whose tree is not the head's (``tree_mismatch``) still covers
   its bead when the branch merged ``main`` after the gate (the merge queue,
   opensrm-d7ky.8, ``r5_merge_queue.py``): ``.claude/r5-merge-verified/<bead>/
   <head>.json`` must name this bead and repo, this head and its tree, the
   verdict's tree as ``gated_tree``, an identical comparison and a green round
   0; the ``main`` it was verified against must be on the PR's base branch
   (GitHub's compare of it with the base ``ahead`` or ``identical``), and the
   compare of the base with the head must be ``ahead`` or ``identical`` too:
   ``main`` is still an ancestor, so the merge adds
   nothing round 0 did not test. A batch verdict is read the same way. Any
   other commit after the verdict still refuses.

Standard library only, Python 3.9 compatible, like the other gate scripts.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r5_record  # noqa: E402  (sibling script)
import shell_scan  # noqa: E402  (sibling script)

DOC_SUFFIXES = (".md", ".rst", ".txt")
# Static assets count as docs only under the MkDocs docs_dir (mkdocs.yml), which
# GitHub Pages publishes as written: an .html or .svg anywhere else (a demo, a
# template a test reads) can be code, and mkdocs.yml changes the build
# (opensrm-73q8).
DOCS_SITE_DIR = "docs-site/"
DOCS_SITE_ASSET_SUFFIXES = (".html", ".svg", ".png", ".jpg", ".gif", ".webp", ".woff2")
LOCK_FILE = "uv.lock"
EXEMPT_BRANCHES = ("release-please--", "dependabot/")
# The words a parse failure must still see to refuse: gh, pr, merge in a row,
# each possibly quoted ("gh" pr merge runs as gh pr merge does).
MERGE_WORDS = re.compile(r"""(?<![\w-])['"]?gh['"]?\s+['"]?pr['"]?\s+['"]?merge(?![\w-])""")
BEAD = re.compile(r"\bopensrm-[0-9a-z]+(?:\.[0-9]+)*\b")
PR_URL = re.compile(r"^https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)/?$")
# The code this check reads gate records with, in the front door
# (opensrm-pu5l): r5_record.py builds them, with r5_findings.py's lens and
# severity tables. The hook runs main's copies, never a PR's.
FRONT_DOOR = "nthlayer"
READERS = ("scripts/r5_record.py", "scripts/r5_findings.py")
MERGE_VERIFIED_DIR = "r5-merge-verified"  # r5_merge_queue.py's VERIFIED_DIR


class Refused(Exception):
    """The merge is refused; the message says why. ``bootstrap`` is set when
    the refusal is the archive-format case (``reader_change``): "changes" or
    "may change", else None. It is the structured form of that case, for
    callers and tests; the message carries the same fact for the session."""

    def __init__(self, message: str, bootstrap: str | None = None):
        super().__init__(message)
        self.bootstrap = bootstrap


class GhError(RuntimeError):
    """gh failed or printed something unreadable."""


def gh(args: list) -> str:
    """Run gh; its stdout, or GhError. The one place this script calls out."""
    try:
        out = subprocess.run(["gh", *args], capture_output=True, text=True, check=False,
                             timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GhError(f"gh {' '.join(args[:3])}: {exc}") from exc
    if out.returncode != 0:
        raise GhError(f"gh {' '.join(args[:3])}: exit {out.returncode}: "
                      f"{out.stderr.strip()[:200]}")
    return out.stdout


# ------------------------------------------------------------ command parse

def merges_in(command: str) -> list[list[str]]:
    """The argument lists of each ``gh pr merge`` in a shell command, read by
    the shared scanner (``shell_scan``, opensrm-o930): a heredoc body is data,
    redirections are not arguments (opensrm-6kqs.18), and a substitution's
    body, quoted or not, is a command of its own."""
    try:
        commands = shell_scan.commands_in(command)
    except ValueError as exc:  # an unclosed quote or substitution
        # Refused only when the words themselves are there (opensrm-6kqs.18):
        # in a row once the unclosed part runs to the end, or in the text as
        # written. Prose that mentions gh and merge apart is no merge.
        text = shell_scan.without_heredocs(command)
        if MERGE_WORDS.search(text) or any(
                _merge_at(shell_scan.arguments(words)) is not None
                for words in shell_scan.commands_in(command, strict=False)):
            raise Refused(f"cannot parse the command ({exc}), and it may run "
                          "gh pr merge") from exc
        return []
    merges = []
    for words in commands:
        args = shell_scan.arguments(words)
        at = _merge_at(args)
        if at is not None:
            merges.append(args[at + 3:])
    return merges


def _merge_at(args: list) -> int | None:
    """Where ``gh pr merge`` starts in a simple command's arguments (after
    any assignments or wrappers before it, ``sudo gh``, ``/usr/bin/gh``), or
    None."""
    for i in range(len(args) - 2):
        if Path(args[i]).name == "gh" and args[i + 1:i + 3] == ["pr", "merge"]:
            return i
    return None


def binding_of(args: list) -> tuple[bool, str | None]:
    """(``--auto`` given, the ``--match-head-commit`` value or None)."""
    auto, match = False, None
    for i, a in enumerate(args):
        if a == "--auto":
            auto = True
        elif a.startswith("--auto="):
            # gh reads the value as a Go bool (strconv.ParseBool): only its
            # false spellings leave auto-merge off.
            auto = a.split("=", 1)[1].lower() not in ("false", "f", "0")
        elif a == "--match-head-commit" and i + 1 < len(args):
            match = args[i + 1]
        elif a.startswith("--match-head-commit="):
            match = a.split("=", 1)[1]
    return auto, match


def target_of(args: list) -> tuple[str, str]:
    """(owner/repo, number) a ``gh pr merge`` names, or Refused."""
    repo, positional, i = None, [], 0
    while i < len(args):
        a = args[i]
        if a in ("-R", "--repo"):
            if i + 1 >= len(args):
                raise Refused(f"{a} has no value")
            repo, i = args[i + 1], i + 2
            continue
        if a.startswith("--repo="):
            repo = a.split("=", 1)[1]
        elif a.startswith("-R") and len(a) > 2:
            repo = a[2:]
        elif not a.startswith("-"):
            positional.append(a)
        elif a in ("-b", "--body", "-F", "--body-file", "-t", "--subject",
                   "-A", "--author-email", "--match-head-commit"):
            i += 1  # a flag that takes a value: skip it
        i += 1
    if len(positional) != 1:
        raise Refused("name exactly one PR: gh pr merge <number> -R <owner/repo>, or its URL "
                      f"(got {positional or 'none'})")
    pr = positional[0]
    m = PR_URL.match(pr)
    if m:
        if repo is not None and repo != m.group(1):
            raise Refused(f"-R {repo} disagrees with the URL's {m.group(1)}")
        return m.group(1), m.group(2)
    if not pr.isdigit():
        raise Refused(f"name the PR by number or URL, not {pr!r} (a branch resolves "
                      "against a directory the hook cannot see)")
    if repo is None or repo.count("/") != 1:
        raise Refused("pass -R <owner/repo>: a bare number resolves against the shell's "
                      "directory, which the hook cannot see")
    return repo, pr


# ------------------------------------------------------------------ the PR

def pr_facts(repo: str, number: str) -> dict:
    raw = gh(["pr", "view", number, "-R", repo, "--json",
              "headRefOid,headRefName,baseRefName,files,changedFiles,commits"])
    try:
        data = json.loads(raw)
        return {"head": data["headRefOid"], "branch": data["headRefName"],
                "base": data["baseRefName"],
                "files": [f["path"] for f in data["files"]],
                "changed": int(data["changedFiles"]),
                "subjects": [subject_of(c) for c in data["commits"]]}
    except (ValueError, KeyError, TypeError) as exc:
        raise GhError(f"gh pr view {number}: unreadable output ({exc})") from exc


def subject_of(commit: dict) -> str:
    """A commit's whole subject. GitHub cuts a long ``messageHeadline`` with
    "\u2026" and starts ``messageBody`` with "\u2026" and the rest of the
    subject; the two are joined, or a bead id at the end of a long subject
    would never be required (opensrm-thm6.2, edge-cases). A cut headline whose
    rest is not in the body cannot be read, and is an error, never a guess."""
    headline = commit["messageHeadline"]
    if not headline.endswith("\u2026"):
        return headline
    rest = (commit.get("messageBody") or "").split("\n", 1)[0]
    if not rest.startswith("\u2026"):
        raise ValueError(f"commit subject cut by GitHub with no continuation: {headline!r}")
    return headline[:-1] + rest[1:]


def is_doc(path: str) -> bool:
    """Whether a changed file (or a renamed file's previous path) is a doc."""
    lower = path.lower()
    if lower.endswith(DOC_SUFFIXES):
        return True
    return path.startswith(DOCS_SITE_DIR) and lower.endswith(DOCS_SITE_ASSET_SUFFIXES)


def exemption(facts: dict) -> str | None:
    """Why the PR needs no gate record, or None."""
    for prefix in EXEMPT_BRANCHES:
        if facts["branch"].startswith(prefix):
            return f"branch {facts['branch']} ({prefix.rstrip('-/')})"
    files = facts["files"]
    if files and facts["changed"] <= len(files) and \
            all(is_doc(f) for f in files):
        return f"doc-only ({len(files)} file{'s' if len(files) != 1 else ''})"
    return None


def lock_refresh(repo: str, number: str, facts: dict) -> bool:
    """Whether the PR only modifies the root ``uv.lock`` (opensrm-hecqw).
    ``gh pr view`` names the file; the files API says how it changed, so a
    lock added, deleted or renamed from another file is not a refresh."""
    if facts["files"] != [LOCK_FILE] or facts["changed"] != 1:
        return False
    out = gh(["api", "--paginate", f"repos/{repo}/pulls/{number}/files", "--jq",
              '.[] | .status + " " + .filename'])
    return out.splitlines() == [f"modified {LOCK_FILE}"]


def require_binding(repo: str, number: str, head: str, args: list) -> None:
    """Refuse a merge not bound to ``head``. The PR is judged now and merged
    later (much later with ``--auto``): unbound, a push in between would merge
    a tree nobody judged."""
    auto, match = binding_of(args)
    if auto:
        raise Refused(f"{repo}#{number}: --auto merges whatever head the PR has later, "
                      "which this check never sees; merge without it")
    if match is None or match.lower() != head.lower():
        raise Refused(f"{repo}#{number}: bind the merge to the head judged: add "
                      f"--match-head-commit {head}"
                      + ("" if match is None else f" (got {match})"))


def renamed_from(repo: str, number: str) -> list[str]:
    """The previous paths of the PR's renamed files: ``gh pr view`` lists only
    the new path, so a .py renamed to .md would otherwise read as a doc."""
    out = gh(["api", "--paginate", f"repos/{repo}/pulls/{number}/files", "--jq",
              ".[] | select(.previous_filename != null) | .previous_filename"])
    return [line for line in out.splitlines() if line.strip()]


def beads_in(subjects: list) -> list[str]:
    """Bead names in commit subjects, first seen first. GitHub's
    ``messageHeadline`` cuts a long subject with "…": its last word is then
    a fragment ("[opensrm-6kq…"), never a bead, so it is dropped."""
    seen: list[str] = []
    for s in subjects:
        if s.endswith("\u2026"):
            s = s.rsplit(None, 1)[0] if len(s.split()) > 1 else ""
        for b in BEAD.findall(s):
            if b not in seen:
                seen.append(b)
    return seen


def archives_for(root: Path, bead: str, repo_name: str) -> list[Path]:
    """The archives r5-supervise's Final step 3a may have written for a bead,
    then the verdict.json of each epic-executor run of it, oldest first."""
    ident = bead[len("opensrm-"):]
    stems = dict.fromkeys([ident, ident.replace(".", "-")])
    out: list[Path] = []
    for stem in stems:
        # 3a's second name carries the repo, by whatever name it was given
        # ("-common", "-frontdoor"): every one is read, and judge() keeps only
        # those whose record names this bead and this repo.
        for p in [root / ".claude" / f"r5-state-{stem}-completed.json",
                  *sorted((root / ".claude").glob(f"r5-state-{stem}-*-completed.json"))]:
            if p.is_file() and p not in out:
                out.append(p)
    out += sorted((root / ".claude" / "r5-reports" / bead).glob("epic-*/verdict.json"))
    return out


def batch_archives(root: Path) -> list[tuple[Path, dict]]:
    """Every archive of a grouped gate, with its parsed record: one whose
    audit trail holds a ``batch_declared`` event (opensrm-thm6.3), whatever
    its name says. Parsed once, so a file rewritten under the scan is never
    read twice."""
    out = []
    for path in sorted((root / ".claude").glob("r5-state-*-completed.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # not a batch anyone can read; a per-bead archive reports it
        trail = data.get("audit_trail") if isinstance(data, dict) else None
        if isinstance(trail, list) and any(
                isinstance(e, dict) and e.get("event") == r5_record.BATCH_DECLARED for e in trail):
            out.append((path, data))
    return out


def merge_verified(root: Path, repo: str, bead: str, head: str, tree: str,
                   gated_tree: str, base: str) -> tuple:
    """(True, record name) when ``r5_merge_queue.py verify`` recorded that the
    gate's change came through a merge of main unchanged, round 0 green, for
    exactly this head and tree, and ``base`` is still an ancestor of the head
    on GitHub; else (False, why) (opensrm-d7ky.8)."""
    path = root / ".claude" / MERGE_VERIFIED_DIR / bead / f"{head.lower()}.json"
    if not path.is_file():
        return False, f"no merge_verified for head {head[:12]}"
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"{path.name}: unreadable ({exc})"
    if not isinstance(rec, dict):
        return False, f"{path.name}: not a merge_verified record"
    want = {"event": "merge_verified", "bead": bead, "repo": repo.split("/", 1)[1],
            "head_sha": head.lower(), "head_tree": tree, "gated_tree": gated_tree}
    for key, value in want.items():
        if rec.get(key) != value:
            return False, f"merge_verified {key} is {rec.get(key)!r}, not {value!r}"
    comparison = rec.get("comparison")
    if not isinstance(comparison, dict) or comparison.get("identical") is not True:
        return False, "merge_verified does not hold an identical comparison"
    problems = r5_record._step_problems(rec.get("steps"))
    if problems:
        return False, "merge_verified round 0: " + "; ".join(problems)
    red = [s["name"] for s in rec["steps"] if s["exit"] != 0]
    if red:
        return False, f"merge_verified round 0 is red: {', '.join(red)}"
    verified_main = rec.get("main")
    if not (isinstance(verified_main, str) and r5_record._full_sha(verified_main)):
        return False, f"merge_verified main is {verified_main!r}, not a full SHA"
    try:
        on_base = gh(["api", f"repos/{repo}/compare/{verified_main}...{base}",
                      "--jq", ".status"]).strip()
    except GhError as exc:
        return False, f"cannot compare the verified main with {base}: {exc}"
    if on_base not in ("ahead", "identical"):
        # verified against a "main" that is not on the base branch: the
        # updated diff would have left that commit's change out
        return False, (f"merge_verified main {verified_main[:12]} is not on {base} "
                       f"(compare: {on_base})")
    try:
        status = gh(["api", f"repos/{repo}/compare/{base}...{head}", "--jq", ".status"]).strip()
    except GhError as exc:
        return False, f"cannot compare {base} with the head: {exc}"
    if status not in ("ahead", "identical"):
        return False, (f"{base} moved since the merge was verified (compare: {status}): "
                       "merge it in and verify again")
    return True, path.name


def batch_cover(root: Path, beads: list, name: str, tree: str, merged=None) -> tuple:
    """(archive, batch bead) of the one grouped gate whose CLEAN verdict for
    ``tree`` in repo ``name`` covers every bead, else (None, reasons,
    unreadable) for the batches that name one of them (opensrm-thm6.4)."""
    wanted = set(beads)
    reasons: list[str] = []
    unreadable = False
    for path, data in batch_archives(root):
        try:
            built = r5_record.build(data)
        except r5_record.BuildRefused as exc:
            declared = [e for e in data["audit_trail"] if isinstance(e, dict)
                        and e.get("event") == r5_record.BATCH_DECLARED]
            listed = declared[0].get("members") if declared else None
            named = {b for b in (data.get("target_bead"),
                                 *(listed if isinstance(listed, list) else ()))
                     if isinstance(b, str)}
            if wanted & named:
                reasons.append(f"{path.name}: batch record_refused: {exc}")
                unreadable = True
            continue
        cover = {built["bead"], *(built.get("members") or ()),
                 *(d["bead"] for d in built.get("dropped") or ())}
        if not wanted & cover:
            continue
        batch = built["bead"]
        if built["repo"] != name:
            reasons.append(f"{path.name}: batch {batch} gated repo {built['repo']}, not {name}")
            continue
        outside = [b for b in beads if b not in cover]
        if outside:
            reasons.append(f"{path.name}: batch {batch} does not cover {', '.join(outside)}")
            continue
        result = r5_record.check(built, tree)
        if result["ok"]:
            return path, batch
        if result["reason"] == "tree_mismatch" and merged is not None:
            ok, why = merged(batch, result["tree_sha"])
            if ok:
                return path, f"{batch} (merged with main, {why})"
            result["detail"] += f"; {why}"
        reasons.append(f"{path.name}: batch {batch}: {result['reason']}: {result['detail']}")
    return None, reasons, unreadable


def reader_change(facts: dict, repo_name: str) -> str | None:
    """Whether the PR "changes" or "may change" (its file list is truncated)
    the front door's record readers, or None (opensrm-pu5l)."""
    if repo_name != FRONT_DOOR:
        return None
    if any(f in READERS for f in facts["files"]):
        return "changes"
    if facts["changed"] > len(facts["files"]):
        return "may change"
    return None


def head_tree(repo: str, sha: str) -> str:
    tree = gh(["api", f"repos/{repo}/commits/{sha}", "--jq", ".commit.tree.sha"]).strip()
    if not r5_record._full_sha(tree):
        raise GhError(f"commit {sha} has no readable tree ({tree[:60]!r})")
    return tree


def judge(root: Path, repo: str, number: str, args: list = ()) -> str:
    """Why the merge may go ahead, or Refused. ``args`` are the merge's own
    arguments: a gated merge, or a lock refresh's, must be bound to the head
    judged."""
    try:
        facts = pr_facts(repo, number)
    except GhError as exc:
        raise Refused(f"cannot read PR {repo}#{number}: {exc}") from exc
    why = exemption(facts)
    if why and why.startswith("doc-only"):
        try:
            code = [p for p in renamed_from(repo, number) if not is_doc(p)]
        except GhError as exc:
            raise Refused(f"cannot read the renames of {repo}#{number}: {exc}") from exc
        if code:
            why = None  # a file renamed into a doc name was not a doc
    if why:
        return f"{repo}#{number} exempt: {why}"
    try:
        refresh = lock_refresh(repo, number, facts)
    except GhError as exc:
        raise Refused(f"cannot read the files of {repo}#{number}: {exc}") from exc
    if refresh:
        require_binding(repo, number, facts["head"], list(args))
        return f"{repo}#{number} exempt: lock refresh (modifies only {LOCK_FILE})"
    beads = beads_in(facts["subjects"])
    if not beads:
        raise Refused(f"{repo}#{number}: no opensrm-<id> in any commit subject, so no gate "
                      "record to check (a doc-only PR changes only .md/.rst/.txt files, "
                      "or static assets under docs-site/; a lock refresh modifies only "
                      f"{LOCK_FILE})")
    try:
        tree = head_tree(repo, facts["head"])
    except GhError as exc:
        raise Refused(f"cannot read the head tree of {repo}#{number}: {exc}") from exc
    head = facts["head"]
    require_binding(repo, number, head, list(args))
    name = repo.split("/", 1)[1]

    def merged(bead: str, gated_tree: str) -> tuple:
        return merge_verified(root, repo, bead, head, tree, gated_tree, facts["base"])

    # Every bead named in a subject must be covered by its own CLEAN verdict
    # for this tree. One gated bead never vouches for another (opensrm-thm6.2:
    # nthlayer#240 merged opensrm-xfxx's commit on opensrm-n2xc's verdict).
    covered: dict[str, str] = {}
    reasons = []
    unreadable = False  # main's builder refused a record of a bead left uncovered
    for bead in beads:
        paths = archives_for(root, bead, name)
        bead_reasons = []
        bead_unreadable = False  # main's builder refused one of this bead's records
        if not paths:
            bead_reasons.append(f"{bead}: no archive (.claude/r5-state-{bead[8:]}-completed.json); "
                                "gate it first")
        for path in paths:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                bead_reasons.append(f"{path.name}: unreadable ({exc})")
                continue
            if isinstance(data, dict) and "audit_trail" in data and \
                    data.get("target_bead") != bead:
                bead_reasons.append(f"{path.name}: record of {data.get('target_bead')}, not {bead}")
                continue
            try:
                record_repo = r5_record.build(data).get("repo") if isinstance(data, dict) else None
            except r5_record.BuildRefused:
                record_repo = None  # check() names the refusal below
            if record_repo is not None and record_repo != name:
                bead_reasons.append(f"{path.name}: gated repo {record_repo}, not {name}")
                continue
            result = r5_record.check(data, tree)
            if result["ok"]:
                covered[bead] = path.name
                break
            if result["reason"] == "tree_mismatch":
                ok, why = merged(bead, result["tree_sha"])
                if ok:
                    covered[bead] = f"{path.name}, merged with main: {why}"
                    break
                result["detail"] += f"; {why}"
            bead_reasons.append(f"{path.name}: {result['reason']}: {result['detail']}")
            bead_unreadable = bead_unreadable or result["reason"] == "record_refused"
        if bead not in covered:
            reasons += bead_reasons
            unreadable = unreadable or bead_unreadable
    if len(covered) == len(beads):
        return (f"{repo}#{number}: verdict CLEAN for tree {tree} for every bead in its "
                "commit subjects: "
                + ", ".join(f"{bead} ({archive})" for bead, archive in covered.items()))
    # A grouped gate: one batch verdict covers every bead or none of them
    # (grouped-gate.md item 8); it never tops up per-bead verdicts.
    found = batch_cover(root, beads, name, tree, merged)
    if found[0] is not None:
        path, batch = found
        return (f"{repo}#{number}: verdict CLEAN for tree {tree} from batch {batch} "
                f"({path.name}), which covers every bead in its commit subjects: "
                + ", ".join(beads))
    reasons += found[1]
    unreadable = unreadable or found[2]
    missing = [bead for bead in beads if bead not in covered]
    message = (f"{repo}#{number} (head {facts['head'][:12]}, tree {tree[:12]}): "
               f"not gated for this tree: {', '.join(missing)}"
               + (f" (gated: {', '.join(covered)})" if covered else "")
               + ". " + "; ".join(reasons))
    change = reader_change(facts, name) if unreadable else None
    if change:
        # Still refused: a PR's own reader never judges it (Rob, 2026-12-01).
        message += (f". This PR {change} {' or '.join(READERS)}, which this check "
                    "reads gate records with, and main's copy refused the record: a "
                    "record in the PR's new format is expected to be unreadable to "
                    "main (the archive-format bootstrap, opensrm-pu5l). If the gate "
                    "was CLEAN for this tree, the owner merges by hand "
                    "(docs/r5-gate.md, \"A PR that changes the record format\")")
    raise Refused(message, bootstrap=change)


# --------------------------------------------------------------------- CLI

def hook(root: Path, payload: str) -> int:
    try:
        data = json.loads(payload)
        command = data.get("tool_input", {}).get("command", "")
    except (ValueError, AttributeError):
        command = None
    if not isinstance(command, str):
        if "pr merge" not in payload:
            return 0  # not a payload this hook can read, and no merge in it
        print("r5-merge-check: merge refused [opensrm-6kqs.6]: the hook payload is "
              "unreadable and mentions pr merge, so the merge cannot be judged.",
              file=sys.stderr)
        return 2
    if "merge" not in command:
        return 0
    try:
        merges = merges_in(command)
        for args in merges:
            print(f"r5-merge-check: {judge(root, *target_of(args), args)}", file=sys.stderr)
    except Refused as exc:
        print(f"r5-merge-check: merge refused [opensrm-6kqs.6]: {exc}. Gate the bead "
              "(/r5-supervise), or the owner merges by hand.", file=sys.stderr)
        return 2
    return 0


def main(argv: list) -> int:
    usage = ("usage: r5_merge_check.py hook --root <dir>  (payload on stdin)\n"
             "       r5_merge_check.py pr --root <dir> -R <owner/repo> <number>")
    if len(argv) < 3 or argv[0] not in ("hook", "pr") or argv[1] != "--root":
        print(usage, file=sys.stderr)
        return 1
    root = Path(argv[2])
    if argv[0] == "hook":
        if len(argv) != 3:
            print(usage, file=sys.stderr)
            return 1
        return hook(root, sys.stdin.read())
    try:
        result = judge(root, *target_of(argv[3:]), argv[3:])
    except Refused as exc:
        print(f"r5-merge-check: refused: {exc}", file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
