"""Make every document path the benchmark names resolvable on case- and normalization-sensitive filesystems.

The benchmark JSON names a few documents in Unicode NFD form while the archive stores them in NFC.
macOS resolves either form to the same file; Linux does not. For each benchmark path that does not
resolve but whose NFC form does, add a relative symlink under the benchmark's spelling. A no-op on macOS.

    python bench/corpus_names.py
"""

from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    corpus = ROOT / "data/corpus"
    paths = set()
    for f in sorted((ROOT / "data/benchmarks").glob("*.json")):
        for t in json.loads(f.read_text())["tests"]:
            paths.update(s["file_path"] for s in t["snippets"])
    linked = 0
    for p in sorted(paths):
        dest = corpus / p
        if dest.exists():
            continue
        target = corpus / unicodedata.normalize("NFC", p)
        if not target.is_file():
            sys.exit(f"benchmark document missing from the corpus: {p}")
        dest.symlink_to(target.name)
        linked += 1
    print(f"{len(paths)} benchmark documents resolve ({linked} linked to their NFC file name)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
