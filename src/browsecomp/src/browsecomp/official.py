# SPDX-License-Identifier: MIT
"""Load selected, checksum-verified BrowseComp records in private runner memory.

Dataset pins and checksum-first loading are adapted from Zhengyang Guo's
(Brian, @JoyboyBrian) BrowseComp adapter in harbor-framework/adapters#44 at
eab4f47041f7977126683d632f6fdcfd86f8765f, files ``official.py`` and ``adapter.py``.
The key derivation and decryption helpers are ported from OpenAI simple-evals
at 652c89d0ca9df547706735883097e9537d40dc47, retaining the notice below.
No prompt, grader, or candidate implementation is imported from that adapter.

This module writes no dataset files. Its returned records are private runtime
inputs, and must not be serialized into public scaffolds or run summaries.
"""

# MIT License
#
# Copyright (c) 2024 OpenAI
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import base64
import csv
import hashlib
import io
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

OFFICIAL_DATASET_URL = (
    "https://openaipublic.blob.core.windows.net/simple-evals/browse_comp_test_set.csv"
)
OFFICIAL_DATASET_SHA256 = (
    "7b24471cd5b3eb2a46830a14802b5c029ea62f488ff75a0f88af7923d1454abf"
)
OFFICIAL_TASK_COUNT = 1266
_REQUIRED_COLUMNS = frozenset({"problem", "answer", "problem_topic", "canary"})


@dataclass(frozen=True, slots=True, repr=False)
class OfficialRow:
    """One private record, addressed by its zero-based index in the official CSV.

    The default repr deliberately omits benchmark content.
    """

    index: int
    question: str
    answer: str


def derive_key(password: str, length: int) -> bytes:
    """Derive a fixed-length key using OpenAI's reference algorithm."""
    hasher = hashlib.sha256()
    hasher.update(password.encode())
    key = hasher.digest()
    return key * (length // len(key)) + key[: length % len(key)]


def decrypt(ciphertext_b64: str, password: str) -> str:
    """Decrypt an official BrowseComp field using OpenAI's XOR scheme."""
    encrypted = base64.b64decode(ciphertext_b64)
    key = derive_key(password, len(encrypted))
    decrypted = bytes(a ^ b for a, b in zip(encrypted, key, strict=True))
    return decrypted.decode()


def _read_verified_dataset(source: Path | None) -> bytes:
    if source is None:
        with urlopen(OFFICIAL_DATASET_URL, timeout=60) as response:
            payload = response.read()
    else:
        payload = source.read_bytes()
    if hashlib.sha256(payload).hexdigest() != OFFICIAL_DATASET_SHA256:
        raise ValueError("BrowseComp dataset checksum does not match the official pin")
    return payload


def _parse_verified_dataset(payload: bytes) -> list[dict[str, str]]:
    try:
        reader = csv.DictReader(
            io.StringIO(payload.decode("utf-8"), newline=""), strict=True
        )
        if reader.fieldnames is None or not _REQUIRED_COLUMNS.issubset(
            reader.fieldnames
        ):
            raise ValueError("BrowseComp CSV is missing required columns")
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error):
        raise ValueError("BrowseComp CSV is not valid UTF-8 CSV") from None
    if len(rows) != OFFICIAL_TASK_COUNT:
        raise ValueError(
            f"BrowseComp CSV must contain exactly {OFFICIAL_TASK_COUNT} rows"
        )
    # Reject truncated/overlong records without revealing any encrypted values.
    for index, row in enumerate(rows):
        if None in row or any(
            not isinstance(row.get(field), str) or not row[field]
            for field in ("problem", "answer", "canary")
        ):
            raise ValueError(f"BrowseComp CSV row {index} has missing or extra fields")
    return rows


def load_official_rows(
    indices: Iterable[int], *, source: Path | None = None
) -> list[OfficialRow]:
    """Verify the official CSV and decrypt only requested zero-based rows.

    ``source`` may name an offline copy; it receives the same mandatory checksum
    and row-count checks as a download from the pinned official URL. There is no
    unverified-input mode. Duplicate indices are returned once, in caller order.
    The checksum is checked before CSV decoding or parsing. No data is fetched
    for an empty selection, and invalid indices fail before file/network access.
    """
    requested = list(indices)
    for index in requested:
        if type(index) is not int or not 0 <= index < OFFICIAL_TASK_COUNT:
            raise ValueError("BrowseComp row indices must be integers in dataset range")
    selected = list(dict.fromkeys(requested))
    if not selected:
        return []
    rows = _parse_verified_dataset(_read_verified_dataset(source))
    records = []
    for index in selected:
        row = rows[index]
        try:
            question = decrypt(row["problem"], row["canary"])
            answer = decrypt(row["answer"], row["canary"])
        except (ValueError, UnicodeDecodeError):
            raise ValueError(
                f"BrowseComp CSV row {index} cannot be decrypted"
            ) from None
        records.append(OfficialRow(index=index, question=question, answer=answer))
    return records
