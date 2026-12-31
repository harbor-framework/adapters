"""Tests of the validate_score.py command."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GATE = Path(__file__).with_name("validate_score.py")
NAMES = ("Soprano", "Alto", "Tenor", "Bass")
FINAL = '<barline location="right"><bar-style>light-heavy</bar-style></barline>'


def part(number, measures=None):
    sign, line = ("F", 4) if number == 4 else ("G", 2)
    clef = f"<clef><sign>{sign}</sign><line>{line}</line></clef>"
    if measures is None:
        measures = f"<measure><attributes>{clef}</attributes>{FINAL}</measure>"
    return f'<part id="P{number}">{measures}</part>'


def score(namespace=""):
    listed = "".join(
        f'<score-part id="P{n}"><part-name> {name} </part-name></score-part>'
        for n, name in enumerate(NAMES, 1)
    )
    parts = "".join(part(n) for n in range(1, 5))
    return f"<score-partwise{namespace}><part-list>{listed}</part-list>{parts}</score-partwise>"


VALID = score()
INVALID = {
    "root": VALID.replace("score-partwise", "score-timewise"),
    "missing score-part": VALID.replace(
        '<score-part id="P4"><part-name> Bass </part-name></score-part>', ""
    ),
    "score-part order": VALID.replace('<score-part id="P1">', '<score-part id="P0">'),
    "part name": VALID.replace("Alto", "Contralto"),
    "missing part": VALID.replace(part(4), ""),
    "part order": VALID.replace(part(1) + part(2), part(2) + part(1)),
    "no measure": VALID.replace(part(3), part(3, "")),
    "treble clef sign": VALID.replace("<sign>G</sign>", "<sign>C</sign>", 1),
    "treble clef line": VALID.replace("<line>2</line>", "<line>1</line>", 1),
    "bass clef": VALID.replace("<sign>F</sign><line>4</line>", "<sign>G</sign><line>2</line>"),
    "octave change": VALID.replace(
        "</line></clef>", "</line><clef-octave-change>-1</clef-octave-change></clef>", 1
    ),
    "missing barline": VALID.replace(FINAL, "", 1),
    "barline style": VALID.replace("light-heavy", "light-light", 1),
    "barline location": VALID.replace('location="right"', 'location="left"', 1),
    "barline before the last measure": VALID.replace("</part>", "<measure/></part>", 1),
}


class ValidateScoreTest(unittest.TestCase):
    def check(self, content, status, error):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.musicxml"
            if content is not None:
                path.write_bytes(content.encode())
            result = subprocess.run([sys.executable, GATE, path], capture_output=True)
            expected = b"" if error is None else b'{"error":"%s"}\n' % error.encode()
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (status, b"", expected)
            )
            if content is None:
                self.assertFalse(path.exists())
            else:
                self.assertEqual(path.read_bytes(), content.encode())

    def test_valid(self):
        self.check(VALID, 0, None)
        self.check(score(' xmlns="http://www.musicxml.org/ns/musicxml"'), 0, None)
        self.check(VALID.replace(' location="right"', ""), 0, None)

    def test_invalid_layout(self):
        for name, content in INVALID.items():
            with self.subTest(name):
                self.assertNotEqual(content, VALID)
                self.check(content, 1, "layout")

    def test_unreadable(self):
        self.check(None, 2, "read")

    def test_malformed(self):
        self.check("<score-partwise>", 2, "xml")


if __name__ == "__main__":
    unittest.main()
