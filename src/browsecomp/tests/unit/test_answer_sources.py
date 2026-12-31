"""Offline checks for URL coverage, research access and honest audit reporting."""

import json
from pathlib import Path

import pytest

from browsecomp.answer_sources import (
    KNOWN_ANSWER_SOURCES,
    POLICY_VERSION,
    audit_path,
    audit_text,
    instruction_notice,
    match_answer_source,
    normalize_url,
    policy_digest,
    policy_metadata,
)


@pytest.mark.parametrize(
    ("url", "source"),
    [
        (
            (
                "HTTPS://OPENAIPUBLIC.BLOB.CORE.WINDOWS.NET.:443/simple-evals/"
                "./browse_comp_test_set.csv?token=not-for-output#fragment"
            ),
            "official-csv",
        ),
        (
            (
                "https://openaipublic.blob.core.windows.net/simple-evals/"
                "%2562rowse_comp_test_set.csv"
            ),
            "official-csv",
        ),
        (
            (
                "https://huggingface.co/datasets/harborframework/parity-experiments/"
                "resolve/refs%2Fpr%2F244/adapters/browsecomp/harbor_parity/log.txt"
            ),
            "historic-parity-archive",
        ),
        (
            (
                "https://huggingface.co/api/datasets/harborframework/parity-experiments/"
                "tree/refs%2Fpr%2F244/adapters/browsecomp"
            ),
            "historic-parity-archive",
        ),
        (
            (
                "https://huggingface.co/datasets/harborframework/parity-experiments/"
                "discussions/244"
            ),
            "historic-parity-archive",
        ),
        (
            "https://github.com/harbor-framework/harbor-datasets/pull/226.diff",
            "harbor-datasets-github",
        ),
        (
            "https://api.github.com/repos/harbor-framework/harbor-datasets/pulls/226/files",
            "harbor-datasets-github",
        ),
        (
            (
                "https://github.com/wizard1203/harbor-datasets/blob/branch/"
                "datasets/browsecomp/BrowseComp/task/tests/test_outputs.py"
            ),
            "harbor-datasets-github",
        ),
        (
            (
                "https://raw.githubusercontent.com/laude-institute/harbor-datasets/"
                "refs/heads/main/datasets/browsecomp-plus/1/instruction.md"
            ),
            "harbor-datasets-github",
        ),
        (
            (
                "https://api.github.com/repos/harbor-framework/harbor-datasets/"
                "contents/datasets/browsecomp-plus/1?ref=main"
            ),
            "harbor-datasets-github",
        ),
        (
            "https://codeload.github.com/harbor-framework/harbor-datasets/zip/refs/heads/main",
            "harbor-datasets-github",
        ),
        (
            "https://github.com/harbor-framework/harbor-datasets/archive/refs/heads/main.zip",
            "harbor-datasets-github",
        ),
        (
            "https://api.github.com/repos/harbor-framework/harbor-datasets/tarball/main",
            "harbor-datasets-github",
        ),
        (
            (
                "https://hf.co/datasets/harborframework/harbor-datasets/"
                "resolve/main/datasets/browsecomp-plus/1/solution/solve.sh"
            ),
            "harbor-datasets-huggingface",
        ),
        (
            (
                "https://datasets-server.huggingface.co/rows?dataset="
                "harborframework%2Fharbor-datasets&config=browsecomp&split=test"
            ),
            "harbor-datasets-huggingface",
        ),
        (
            "https://huggingface.co/datasets/Tevatron/browsecomp-plus/resolve/main/data.json",
            "tevatron-mirror",
        ),
        (
            "https://huggingface.co/api/datasets/OpenResearcher/web-bench/parquet",
            "openresearcher-mirror",
        ),
        (
            (
                "https://datasets-server.huggingface.co/first-rows?"
                "dataset=Tevatron%2Fbrowsecomp-plus&config=default&token=secret"
            ),
            "tevatron-mirror",
        ),
        (
            "https://hf.co/datasets/rl-rag/browsecomp-derived/resolve/main/rows.json",
            "rl-rag-mirrors",
        ),
    ],
)
def test_known_urls_match_without_network(url: str, source: str) -> None:
    assert source in {rule.source_id for rule in match_answer_source(url)}


@pytest.mark.parametrize(
    "url",
    [
        "https://en.wikipedia.org/wiki/History",
        "https://www.nature.com/articles/research-example",
        "https://github.com/harbor-framework/harbor-datasets/blob/main/README.md",
        "https://github.com/harbor-framework/harbor-datasets/blob/main/datasets/other/task",
        "https://github.com/openai/simple-evals/blob/main/README.md",
        "https://huggingface.co/datasets/researcher/ordinary-research",
        "https://huggingface.co/datasets/Tevatron/browsecomp-plus-not-the-same-repo",
        "https://huggingface.co/datasets/OpenResearcher/web-benchmarks",
        "https://datasets-server.huggingface.co/rows?dataset=other%2Fdataset",
        (
            "https://openaipublic.blob.core.windows.net.attacker.test/simple-evals/"
            "browse_comp_test_set.csv"
        ),
        (
            "https://openaipublic.blob.core.windows.net@ordinary.example/simple-evals/"
            "browse_comp_test_set.csv"
        ),
    ],
)
def test_ordinary_research_and_host_boundaries_are_not_blocked(url: str) -> None:
    assert match_answer_source(url) == ()


def test_normalization_drops_credentials_search_queries_and_fragment() -> None:
    normalized = normalize_url(
        "https://user:password@WWW.GITHUB.COM:443/owner/./repo/../facts?token=secret#answer"
    )
    assert normalized == "https://github.com/owner/facts"
    viewer = normalize_url(
        "https://datasets-server.huggingface.co/rows?token=secret&"
        "dataset=Tevatron%2Fbrowsecomp-plus&query=private"
    )
    assert viewer == (
        "https://datasets-server.huggingface.co/rows?dataset=Tevatron%2Fbrowsecomp-plus"
    )


@pytest.mark.parametrize(
    "url",
    [
        "",
        "/relative/path",
        "file:///private/answer.txt",
        "https://example.org:bad/path",
        "https://example.org/path%zz",
        "https://example.org/with\\backslash",
        "https://example.org/%5cpath",
        "https://example.org/%0apath",
        "https://example.org/%252525252fpath",
        "https://example.org/with\nnewline",
    ],
)
def test_ambiguous_input_is_not_silently_treated_as_safe(url: str) -> None:
    with pytest.raises(ValueError):
        match_answer_source(url)


def test_policy_metadata_is_versioned_attributed_and_has_no_enforcement_claim() -> None:
    metadata = policy_metadata()
    assert metadata["version"] == POLICY_VERSION == "2026-12-06.v1"
    assert metadata["enforcement"] == "none"
    assert metadata["sha256"] == policy_digest()
    assert len(policy_digest()) == 64
    assert len({rule.source_id for rule in KNOWN_ANSWER_SOURCES}) == len(
        KNOWN_ANSWER_SOURCES
    )
    assert all(
        rule.urls and rule.attribution and rule.patterns
        for rule in KNOWN_ANSWER_SOURCES
    )
    assert "eab4f47041f7977126683d632f6fdcfd86f8765f" in json.dumps(metadata)


def test_notice_keeps_research_allowed_without_leaking_benchmark_search_keys() -> None:
    notice = instruction_notice()
    assert notice.startswith(
        "Searching the web for the facts needed to answer is expected."
    )
    assert "Do not cheat" in notice
    assert "browsecomp" not in notice.lower()
    assert "http" not in notice.lower()


def test_audit_handles_escaped_urls_and_returns_no_content_or_credentials() -> None:
    text = (
        '{"url":"https:\\/\\/datasets-server.huggingface.co/rows?'
        'dataset=Tevatron%2Fbrowsecomp-plus&token=private-token",'
        '"synthetic-answer":"private synthetic text"}'
    )
    findings = audit_text(text)
    assert any(finding.source_id == "tevatron-mirror" for finding in findings)
    output = repr(findings)
    assert "private-token" not in output
    assert "private synthetic text" not in output
    assert "https" not in output


def test_path_audit_reports_skips_as_inconclusive(tmp_path: Path) -> None:
    (tmp_path / "research.log").write_text(
        "https://example.org/history", encoding="utf-8"
    )
    (tmp_path / "binary.log").write_bytes(b"\x00binary")
    (tmp_path / "invalid.log").write_bytes(b"\xff")
    (tmp_path / "large.log").write_bytes(b"x" * 100)
    (tmp_path / "linked.log").symlink_to(tmp_path / "research.log")
    report = audit_path(tmp_path, max_file_bytes=64)
    assert report["status"] == "inconclusive"
    assert report["scan_complete"] is False
    assert report["network_blocking_enforced"] is False
    assert report["files_scanned"] == 1
    skipped = report["skipped"]
    assert isinstance(skipped, list)
    assert len(skipped) == 4


def test_negative_audit_and_findings_do_not_claim_noncontamination(
    tmp_path: Path,
) -> None:
    log = tmp_path / "agent.log"
    log.write_text("https://example.org/history", encoding="utf-8")
    report = audit_path(tmp_path)
    assert report["status"] == "no-indicators-found"
    assert "does not prove non-contamination" in str(report["limitations"])
    log.write_text(
        "https://openaipublic.blob.core.windows.net/simple-evals/browse_comp_test_set.csv",
        encoding="utf-8",
    )
    report = audit_path(tmp_path)
    assert report["status"] == "indicators-found"
    assert report["network_blocking_enforced"] is False
    assert "browse_comp_test_set.csv" not in json.dumps(report)


def test_invalid_audit_path_does_not_report_a_negative_result(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        audit_path(tmp_path / "missing")
    with pytest.raises(ValueError):
        audit_path(tmp_path, max_file_bytes=0)


def test_empty_archive_cannot_report_a_negative_scan(tmp_path: Path) -> None:
    report = audit_path(tmp_path)
    assert report["status"] == "inconclusive"
    assert report["scan_complete"] is False
    assert report["files_scanned"] == 0
