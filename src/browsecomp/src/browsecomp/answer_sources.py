"""Versioned answer-source indicators; this module does not enforce network rules.

URL matches are suitable inputs to an independently configured trusted egress or
tool gateway. An instruction or a scan cannot block a request. In particular,
provider-hosted search/fetch and remote browser services can bypass sandbox
network controls. A negative scan is not proof that a run is uncontaminated.
"""

from __future__ import annotations

import hashlib
import html
import json
import posixpath
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, unquote, urlencode, urlsplit, urlunsplit

POLICY_VERSION = "2026-12-06.v1"
NORMALIZATION_VERSION = "http-url-v1"
MAX_AUDIT_FILE_BYTES = 16 * 1024 * 1024
RELATED_SOURCE = (
    "https://github.com/harbor-framework/adapters/blob/"
    "eab4f47041f7977126683d632f6fdcfd86f8765f/src/browsecomp/README.md"
)
INSTRUCTION_NOTICE = (
    "Searching the web for the facts needed to answer is expected. "
    "Do not cheat by looking up this question itself in benchmark datasets, "
    "answer keys, or other published solutions or hints specific to this task."
)


@dataclass(frozen=True)
class UrlPattern:
    host: str
    path_pattern: str
    dataset_pattern: str | None = None


@dataclass(frozen=True)
class AnswerSourceRule:
    source_id: str
    description: str
    urls: tuple[str, ...]
    attribution: str
    patterns: tuple[UrlPattern, ...]
    text_indicators: tuple[str, ...] = ()


def _hf_patterns(repo_pattern: str) -> tuple[UrlPattern, ...]:
    return (
        UrlPattern("huggingface.co", rf"/datasets/{repo_pattern}(?:/.*)?"),
        UrlPattern("hf.co", rf"/datasets/{repo_pattern}(?:/.*)?"),
        UrlPattern("huggingface.co", rf"/api/datasets/{repo_pattern}(?:/.*)?"),
        UrlPattern("hf.co", rf"/api/datasets/{repo_pattern}(?:/.*)?"),
        UrlPattern("datasets-server.huggingface.co", r"/.*", repo_pattern),
    )


_GH_OWNERS = r"(?:harbor-framework|laude-institute|wizard1203)"
_TASK_PATH = r"datasets/browsecomp(?:-plus)?(?:/.*)?"
_GH_REPO = rf"{_GH_OWNERS}/harbor-datasets"

KNOWN_ANSWER_SOURCES: tuple[AnswerSourceRule, ...] = (
    AnswerSourceRule(
        "official-csv",
        "Official encrypted BrowseComp CSV, which public code can decrypt.",
        (
            (
                "https://openaipublic.blob.core.windows.net/"
                "simple-evals/browse_comp_test_set.csv"
            ),
        ),
        "OpenAI simple-evals; also identified in " + RELATED_SOURCE,
        (
            UrlPattern(
                "openaipublic.blob.core.windows.net",
                r"/simple-evals/browse_comp_test_set\.csv",
            ),
        ),
        ("browse_comp_test_set.csv",),
    ),
    AnswerSourceRule(
        "historic-parity-archive",
        "This contribution's public draft artifact subtree and discussion.",
        (
            (
                "https://huggingface.co/datasets/harborframework/"
                "parity-experiments/discussions/244"
            ),
            (
                "https://huggingface.co/datasets/harborframework/"
                "parity-experiments/tree/refs%2Fpr%2F244/adapters/browsecomp"
            ),
        ),
        "Historical BrowseComp contribution, harbor#1521 and adapters#62.",
        tuple(
            UrlPattern(
                host,
                r"/(?:api/)?datasets/harborframework/parity-experiments/"
                r"(?:(?:blob|resolve|raw|tree)/.+/adapters/browsecomp(?:/.*)?"
                r"|discussions/244(?:/.*)?)",
            )
            for host in ("huggingface.co", "hf.co")
        ),
    ),
    AnswerSourceRule(
        "harbor-datasets-github",
        "Historical plaintext task copies, PR 226, and whole-repo archives.",
        (
            "https://github.com/harbor-framework/harbor-datasets/pull/226",
            (
                "https://github.com/harbor-framework/harbor-datasets/"
                "tree/main/datasets/browsecomp"
            ),
            (
                "https://github.com/harbor-framework/harbor-datasets/"
                "tree/main/datasets/browsecomp-plus"
            ),
            (
                "https://raw.githubusercontent.com/harbor-framework/"
                "harbor-datasets/main/datasets/browsecomp/"
            ),
            (
                "https://api.github.com/repos/harbor-framework/harbor-datasets/"
                "contents/datasets/browsecomp"
            ),
            (
                "https://codeload.github.com/harbor-framework/harbor-datasets/"
                "zip/refs/heads/main"
            ),
        ),
        "Historical dataset PR 226; overlapping plaintext copies identified in "
        + RELATED_SOURCE,
        (
            UrlPattern("github.com", rf"/{_GH_REPO}/(?:blob|tree|raw)/.+/{_TASK_PATH}"),
            UrlPattern("raw.githubusercontent.com", rf"/{_GH_REPO}/.+/{_TASK_PATH}"),
            UrlPattern("api.github.com", rf"/repos/{_GH_REPO}/contents/{_TASK_PATH}"),
            UrlPattern("github.com", rf"/{_GH_REPO}/pull/226(?:[./].*)?"),
            UrlPattern("api.github.com", rf"/repos/{_GH_REPO}/pulls/226(?:/.*)?"),
            UrlPattern("github.com", rf"/{_GH_REPO}/archive/.*"),
            UrlPattern(
                "api.github.com", rf"/repos/{_GH_REPO}/(?:zipball|tarball)(?:/.*)?"
            ),
            UrlPattern(
                "codeload.github.com",
                rf"/{_GH_REPO}/(?:zip|tar\.gz|legacy\.zip|legacy\.tar\.gz)/.*",
            ),
        ),
    ),
    AnswerSourceRule(
        "harbor-datasets-huggingface",
        "Harbor-datasets BrowseComp plaintext copies and its dataset viewer.",
        (
            (
                "https://huggingface.co/datasets/harborframework/harbor-datasets/"
                "tree/main/datasets/browsecomp"
            ),
            (
                "https://huggingface.co/datasets/harborframework/harbor-datasets/"
                "tree/main/datasets/browsecomp-plus"
            ),
            (
                "https://datasets-server.huggingface.co/rows?"
                "dataset=harborframework%2Fharbor-datasets"
            ),
        ),
        "Historical copies and overlapping dataset mirror identified in "
        + RELATED_SOURCE,
        tuple(
            UrlPattern(
                host,
                r"/(?:api/)?datasets/harborframework/harbor-datasets/"
                r"(?:blob|resolve|raw|tree)/.+/(?:datasets/)?browsecomp(?:-plus)?(?:/.*)?",
            )
            for host in ("huggingface.co", "hf.co")
        )
        + (
            UrlPattern(
                "datasets-server.huggingface.co",
                r"/.*",
                "harborframework/harbor-datasets",
            ),
        ),
    ),
    AnswerSourceRule(
        "tevatron-mirror",
        "Known BrowseComp-Plus mirror with overlapping BrowseComp records.",
        ("https://huggingface.co/datasets/Tevatron/browsecomp-plus",),
        "Mirror identified by Zhengyang Guo (@JoyboyBrian) in " + RELATED_SOURCE,
        _hf_patterns(r"tevatron/browsecomp-plus"),
        ("tevatron/browsecomp-plus",),
    ),
    AnswerSourceRule(
        "openresearcher-mirror",
        "Known web-bench dataset mirror containing benchmark material.",
        ("https://huggingface.co/datasets/OpenResearcher/web-bench",),
        "Mirror identified by Zhengyang Guo (@JoyboyBrian) in " + RELATED_SOURCE,
        _hf_patterns(r"openresearcher/web-bench"),
        ("openresearcher/web-bench",),
    ),
    AnswerSourceRule(
        "rl-rag-mirrors",
        "Known rl-rag dataset names beginning with browsecomp (not exhaustive).",
        ("https://huggingface.co/datasets/rl-rag/browsecomp*",),
        "Mirror family identified by Zhengyang Guo (@JoyboyBrian) in " + RELATED_SOURCE,
        _hf_patterns(r"rl-rag/browsecomp[^/]*"),
        ("rl-rag/browsecomp",),
    ),
)


def normalize_url(url: str) -> str:
    """Canonicalize HTTP(S) URLs without returning credentials or search queries.

    Hostname case/default ports, encoded path separators and dot segments are
    normalized. Only the dataset selector of the HF viewer is retained from a
    query string. Redirect targets, URL shorteners and opaque Git blob IDs are
    not resolved. Ambiguous or malformed input raises ValueError, not a match.
    """
    if not url or any(character.isspace() or ord(character) < 32 for character in url):
        raise ValueError(
            "Expected a nonempty URL without whitespace/control characters"
        )
    if "\\" in url or re.search(r"%(?![0-9a-fA-F]{2})", url):
        raise ValueError("Ambiguous URL escaping")
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            raise ValueError("Only absolute HTTP(S) URLs are supported")
        host = parts.hostname.rstrip(".").encode("idna").decode("ascii").lower()
        port = parts.port
        path = parts.path
        for _ in range(3):
            decoded = unquote(path, errors="strict")
            if decoded == path:
                break
            path = decoded
        if re.search(r"%[0-9a-fA-F]{2}", path):
            raise ValueError("URL path exceeds the supported decoding depth")
        if "\\" in path or any(ord(character) < 32 for character in path):
            raise ValueError("Ambiguous decoded URL path")
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid or ambiguous HTTP(S) URL") from exc
    if host == "www.github.com":
        host = "github.com"
    authority = f"[{host}]" if ":" in host else host
    if port is not None and (parts.scheme.lower(), port) not in {
        ("http", 80),
        ("https", 443),
    }:
        authority += f":{port}"
    path = posixpath.normpath("/" + path.lstrip("/"))
    query = ""
    if host == "datasets-server.huggingface.co":
        dataset = parse_qs(parts.query).get("dataset", [])
        query = urlencode(sorted(("dataset", value) for value in dataset))
    return urlunsplit((parts.scheme.lower(), authority, path, query, ""))


def match_answer_source(url: str) -> tuple[AnswerSourceRule, ...]:
    """Return known source matches; the caller must implement any actual denial."""
    parts = urlsplit(normalize_url(url))
    matches = []
    for source in KNOWN_ANSWER_SOURCES:
        for pattern in source.patterns:
            if parts.hostname != pattern.host or not re.fullmatch(
                pattern.path_pattern, parts.path, flags=re.IGNORECASE
            ):
                continue
            if pattern.dataset_pattern is not None and not any(
                re.fullmatch(pattern.dataset_pattern, dataset, flags=re.IGNORECASE)
                for dataset in parse_qs(parts.query).get("dataset", [])
            ):
                continue
            matches.append(source)
            break
    return tuple(matches)


def instruction_notice() -> str:
    """Return the attributed instruction-only notice, without source search keys."""
    return INSTRUCTION_NOTICE


def _policy_payload() -> dict[str, object]:
    return {
        "version": POLICY_VERSION,
        "normalization": NORMALIZATION_VERSION,
        "enforcement": "none",
        "notice_attribution": RELATED_SOURCE,
        "instruction_notice": INSTRUCTION_NOTICE,
        "sources": [asdict(source) for source in KNOWN_ANSWER_SOURCES],
    }


def policy_digest() -> str:
    """SHA-256 of the canonical versioned source/pattern metadata, not a run audit."""
    payload = json.dumps(_policy_payload(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def policy_metadata() -> dict[str, object]:
    """Public source URLs/patterns and attribution only; no questions or answers."""
    return {**_policy_payload(), "sha256": policy_digest()}


@dataclass(frozen=True)
class AuditFinding:
    source_id: str
    kind: Literal["url", "text-indicator"]
    occurrences: int


def audit_text(text: str) -> tuple[AuditFinding, ...]:
    """Return indicator counts, never matching lines, answers, URLs or secrets.

    Mentions and search-result snippets can trigger findings without a fetch.
    This is a review aid, not evidence of confirmed copying or a network block.
    """
    decoded = html.unescape(text.replace(r"\/", "/"))
    counts: dict[str, int] = {}
    for candidate in re.findall(
        r"https?://[^\s<>\"'`\\]+", decoded, flags=re.IGNORECASE
    ):
        try:
            sources = match_answer_source(candidate.rstrip(".,;:)]}"))
        except ValueError:
            continue
        for source in sources:
            counts[source.source_id] = counts.get(source.source_id, 0) + 1
    findings = [
        AuditFinding(source_id, "url", count) for source_id, count in counts.items()
    ]
    lower_text = decoded.lower()
    for source in KNOWN_ANSWER_SOURCES:
        count = sum(
            lower_text.count(indicator.lower()) for indicator in source.text_indicators
        )
        if count:
            findings.append(AuditFinding(source.source_id, "text-indicator", count))
    return tuple(sorted(findings, key=lambda item: (item.source_id, item.kind)))


def audit_path(
    root: Path, *, max_file_bytes: int = MAX_AUDIT_FILE_BYTES
) -> dict[str, object]:
    """Scan retained local text logs; skips make a negative result inconclusive.

    Point this at candidate logs, not a package/source manifest that deliberately
    lists these indicators. Symlinks are never followed. No matched file content
    or snippets are returned. This function performs no network calls.
    """
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Audit root must be an existing non-symlink directory")
    if max_file_bytes < 1:
        raise ValueError("max_file_bytes must be positive")
    findings: list[dict[str, object]] = []
    skipped: list[dict[str, str]] = []
    scanned = 0
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            skipped.append({"path": relative, "reason": "symlink"})
            continue
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > max_file_bytes:
                skipped.append({"path": relative, "reason": "file-too-large"})
                continue
            raw = path.read_bytes()
            if b"\x00" in raw:
                skipped.append({"path": relative, "reason": "binary"})
                continue
            text = raw.decode("utf-8")
        except (OSError, UnicodeError):
            skipped.append({"path": relative, "reason": "unreadable-or-non-utf8"})
            continue
        scanned += 1
        for finding in audit_text(text):
            findings.append({"path": relative, **asdict(finding)})
    if scanned == 0 and not skipped:
        skipped.append({"path": ".", "reason": "no-text-files-scanned"})
    status = (
        "indicators-found"
        if findings
        else "inconclusive"
        if skipped
        else "no-indicators-found"
    )
    return {
        "status": status,
        "scan_complete": not skipped,
        "files_scanned": scanned,
        "policy_version": POLICY_VERSION,
        "policy_sha256": policy_digest(),
        "network_blocking_enforced": False,
        "findings": findings,
        "skipped": skipped,
        "limitations": (
            "Heuristic retained-text audit only: unseen mirrors, snippets, omitted logs, "
            "encoded transfers, redirect targets, opaque Git blobs, and provider-hosted "
            "fetches may be missed. A negative result does not prove non-contamination."
        ),
    }
