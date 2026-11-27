# Stage 2 exam

Written by the Examiner from the stage's requirements alone, sealed before the first build was graded, and kept outside this repository until the stage was accepted.

sha256 `44393e322666650a2ca93eb4bbbe123d5f0a598290b11cafdc06c4fffa87eaf7`. To check it, run this in this folder:

```bash
find . -type f -not -path './results/*' -not -path '*/__pycache__/*' -not -path './.pytest_cache/*' -not -name SEAL.json -not -name SEAL.md -not -name voided.txt -not -name grading.json | LC_ALL=C sort | xargs sha256sum | sha256sum
```

`grading.json` lists every commit this exam graded; `voided.txt`, if present, lists checks voided after a dispute.
