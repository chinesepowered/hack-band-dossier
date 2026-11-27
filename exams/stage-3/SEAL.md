# Stage 3 exam

Written by the Examiner from the stage's requirements alone, sealed before the first build was graded, and kept outside this repository until the stage was accepted.

sha256 `e0dbb6665e813ba3a46f4779de60917b3937a64f8a227d97505920033a6b21f6`. To check it, run this in this folder:

```bash
find . -type f -not -path './results/*' -not -path '*/__pycache__/*' -not -path './.pytest_cache/*' -not -name SEAL.json -not -name SEAL.md -not -name voided.txt -not -name grading.json | LC_ALL=C sort | xargs sha256sum | sha256sum
```

`grading.json` lists every commit this exam graded; `voided.txt`, if present, lists checks voided after a dispute.
