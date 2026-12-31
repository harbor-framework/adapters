"""Offline checks for private loading using invented, encrypted rows only."""

import base64
import csv
import hashlib
import io
import socket
from pathlib import Path

import pytest

from browsecomp import official


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("Synthetic loader tests must not access the network")

    monkeypatch.setattr(official, "urlopen", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)


def _encrypt(value: str, password: str) -> str:
    key = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(
        bytes(byte ^ key[i % len(key)] for i, byte in enumerate(value.encode("utf-8")))
    ).decode("ascii")


def _csv_bytes(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer, fieldnames=["problem", "answer", "problem_topic", "canary"]
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _pin_synthetic(
    payload: bytes, monkeypatch: pytest.MonkeyPatch, *, count: int = 3
) -> None:
    monkeypatch.setattr(
        official, "OFFICIAL_DATASET_SHA256", hashlib.sha256(payload).hexdigest()
    )
    monkeypatch.setattr(official, "OFFICIAL_TASK_COUNT", count)


@pytest.fixture
def synthetic_rows() -> list[dict[str, str]]:
    return [
        {
            "problem": _encrypt(f'Invented question {i}: "雪"\nnext line', f"key-{i}"),
            "answer": _encrypt(f"Invented answer {i}", f"key-{i}"),
            "problem_topic": "invented",
            "canary": f"key-{i}",
        }
        for i in range(3)
    ]


def test_offline_load_verifies_and_decrypts_only_selected_rows(
    synthetic_rows: list[dict[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # An unrequested row cannot be decrypted. Selecting the others must work.
    synthetic_rows[1]["problem"] = "not-decodable-ciphertext"
    payload = _csv_bytes(synthetic_rows)
    _pin_synthetic(payload, monkeypatch)
    source = tmp_path / "invented.csv"
    source.write_bytes(payload)

    records = official.load_official_rows([2, 0, 2], source=source)

    assert [row.index for row in records] == [2, 0]
    assert records[0].question == 'Invented question 2: "雪"\nnext line'
    assert records[0].answer == "Invented answer 2"
    assert records[1].answer == "Invented answer 0"
    assert "Invented" not in repr(records)
    assert "canary" not in repr(records)


def test_download_uses_pinned_url_and_timeout(
    synthetic_rows: list[dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _csv_bytes(synthetic_rows)
    _pin_synthetic(payload, monkeypatch)
    calls: list[tuple[str, int]] = []

    def fake_download(url: str, *, timeout: int) -> io.BytesIO:
        calls.append((url, timeout))
        return io.BytesIO(payload)

    monkeypatch.setattr(official, "urlopen", fake_download)

    assert official.load_official_rows([1])[0].answer == "Invented answer 1"
    assert calls == [(official.OFFICIAL_DATASET_URL, 60)]


def test_checksum_rejects_before_decode_or_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "untrusted.csv"
    source.write_bytes(b"\xffuntrusted payload")

    def forbidden_parse(payload: bytes) -> list[dict[str, str]]:
        pytest.fail("Untrusted bytes must not reach CSV parsing")

    monkeypatch.setattr(official, "_parse_verified_dataset", forbidden_parse)
    with pytest.raises(ValueError, match="checksum"):
        official.load_official_rows([0], source=source)


@pytest.mark.parametrize("indices", [[-1], [1266], [True], [1, True], ["0"]])
def test_invalid_selection_rejects_before_access(indices: list[object]) -> None:
    with pytest.raises(ValueError, match="indices"):
        official.load_official_rows(indices)  # ty: ignore[invalid-argument-type]


def test_empty_selection_does_not_access_dataset() -> None:
    assert official.load_official_rows([]) == []


@pytest.mark.parametrize(
    ("payload", "count", "message"),
    [
        (b"\xff", 3, "UTF-8"),
        (b"problem,answer,canary\na,b,c\n", 1, "required columns"),
        (b"problem,answer,problem_topic,canary\na,b,c,d\n", 3, "exactly 3"),
        (b"problem,answer,problem_topic,canary\na,b,c,d,extra\n", 1, "extra fields"),
        (b"problem,answer,problem_topic,canary\na,b,c\n", 1, "missing or extra"),
    ],
)
def test_checksum_verified_but_malformed_csv_is_rejected(
    payload: bytes,
    count: int,
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _pin_synthetic(payload, monkeypatch, count=count)
    source = tmp_path / "malformed.csv"
    source.write_bytes(payload)

    with pytest.raises(ValueError, match=message):
        official.load_official_rows([0], source=source)


def test_selected_decryption_error_does_not_echo_data(
    synthetic_rows: list[dict[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    synthetic_rows[0]["problem"] = "PRIVATE invalid ciphertext"
    payload = _csv_bytes(synthetic_rows)
    _pin_synthetic(payload, monkeypatch)
    source = tmp_path / "bad-ciphertext.csv"
    source.write_bytes(payload)

    with pytest.raises(ValueError, match="row 0 cannot be decrypted") as error:
        official.load_official_rows([0], source=source)
    assert "PRIVATE" not in str(error.value)
    assert error.value.__suppress_context__ is True
