# Stage 1 exam

Written by the Examiner from the stage's requirements alone, sealed before the first build was graded, and kept outside this repository until the stage was accepted.

sha256 `f4553cecc61296653273201f907f4f547f599bcc3053c943299172e2eb725659`. To check it, run this in this folder:

```bash
find . -type f -not -path './results/*' -not -path '*/__pycache__/*' -not -path './.pytest_cache/*' -not -name SEAL.json -not -name SEAL.md -not -name voided.txt -not -name grading.json | LC_ALL=C sort | xargs sha256sum | sha256sum
```

`grading.json` lists every commit this exam graded; `voided.txt`, if present, lists checks voided after a dispute.
