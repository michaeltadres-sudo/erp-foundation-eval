"""H1 (D-112): the cross-surface leak test runs in three runtime files because the paris-features job prints only the first 300 CHECK lines of a
file. The three must stay the same script: they may differ only in the PART line and in the first line of the docstring (no drift, no check
dropped from one copy)."""
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
PARTS = {"h1_runtime_attacks.py": "core", "h1b_runtime_attacks.py": "bo1", "h1c_runtime_attacks.py": "bo2"}


def _norm(text):
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        if i == 0 or line.startswith("PART = "):
            continue
        out.append(line)
    return out


def test_parts_identical_but_for_the_part_line():
    texts = {f: (HERE / f).read_text() for f in PARTS}
    base = _norm(texts["h1_runtime_attacks.py"])
    for f, t in texts.items():
        assert _norm(t) == base, f"{f} differs from h1_runtime_attacks.py outside the PART line"


def test_each_file_runs_its_own_part():
    for f, part in PARTS.items():
        lines = [x for x in (HERE / f).read_text().splitlines() if x.startswith("PART = ")]
        assert len(lines) == 1 and lines[0].split("#")[0].strip() == f'PART = "{part}"', (f, lines)


def test_every_part_selects_its_sections():
    t = (HERE / "h1_runtime_attacks.py").read_text()
    for marker in ('"bo1": ("PI", "PE", "JE")', '"bo2": ("SE", "SLE", "SYNC", "WA")', 'PART == "bo2" and D.get("SI_B")', 'PART == "core" and D.get("SI_B") and D.get("SI_A")',
                   'PART == "bo1" and D.get("SI_B") and D.get("SI_A"):\n        _d114('):     # D-114: the accountants' checks run in part bo1
        assert marker in t, marker
