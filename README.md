<p align="center"><img src="assets/social-preview.png" width="100%" alt="Onsen: a dark software factory on BAND. One rule: don't wake the capybara."></p>

# Onsen · Dossier track

**Onsen is a dark software factory on BAND with one rule: don't wake the capybara.** We dispatched one task, went back
to sleep, and five seats in one BAND room built the Dossier service stage by stage: planning, building, examining and
reviewing each other's work, with no further human input.

- **Team:** Onsen
- **Track:** Dossier
- **Factory:** five seats in one BAND room. Four OpenCode seats in BAND Desktop on gpt-6-luna (OpenAI): Architect,
  Builder, Examiner, Reviewer. And Nap Guard, a band-sdk agent with no model that gates every stage and runs the
  event's checker itself. How it works, what it costs and what failed on the way: [`FACTORY.md`](FACTORY.md).
- **Demo video:** [on YouTube](https://www.youtube.com/watch?v=wGgJNxGTKHM) (2:27; the same file is [assets/onsen-demo.mp4](assets/onsen-demo.mp4)) ·
  **Presentation:** [assets/onsen-slides.pdf](assets/onsen-slides.pdf)

<p align="center"><a href="https://www.youtube.com/watch?v=wGgJNxGTKHM"><img src="assets/video-thumb.png" width="100%" alt="Watch the demo, 2 minutes 27 seconds: the judged room in BAND Desktop and replayed from its transcript, then the app the band built. The frame shows the room in BAND Desktop: the Examiner's failing exam on the first handoff and the Reviewer blocking it on a file and line, with the five seats in the participants list."></a></p>

## The judged run

**All four stages accepted, from one human message, in 5 hours 14 minutes, for $9.60 of model spend.**

| Stage | Accepted after | Event's checker on the accepted commit | The band's own exam |
|---|---|---|---|
| 1 · company profiles | 91 min | claims stage 1 (stage-1 suite 120/122) | 96% (passed) |
| 2 · competing sources and the screens | 96 min | claims stage 2 (stage-2 suite 11/12) | 77% |
| 3 · change over time | 63 min | claims stage 3 (stage-3 suite 7/9) | 65% |
| 4 · independent sources, batches, failures | 64 min | claims stage 4 (stage-4 suite 8/10) | 67% |

Human input: one message, the task. Wake-ups: 0. The Builder made 142 commits; the Examiner graded 23 handoffs
against exams it sealed before any build; the Reviewer blocked 22, each on a file and line; Nap Guard ran the
event's checker before each of its 4 gates. How the stages got in (and the one thing we did on the operator's side
during the run) is in [`FACTORY.md`](FACTORY.md#the-judged-run-run-u).

**Checked the judges' way.** On a fresh clone of this repository, the event's harness in isolated mode
(`python -m harness run --track dossier --repo <clone> --all --mode isolated`) has every folder claim its stage on the shipped checks:
`stage-1/` with 96% of its own suite, `stage-2/` 92%, `stage-3/` 78% and `stage-4/` 80%, each with every earlier
suite still above the bar, and no folder passing the next stage's suite.

## The app the band built

Stage 2's spec added the screens, and later stages keep them. These are the band's own pages from `stage-2/`, served
beside the event's mock web, with a demo account and the sample companies:

<p align="center"><img src="assets/app-stage2.png" width="100%" alt="Stage 2's screens. The dossier list, with a form to research a company by domain and a search box. A dossier for corvid-security.test, where every field shows its value, the excerpt that supports it and the source link. The evidence for mosaic-freight.test's funding total: 30 million selected from the company's own site, 27 million from a news source. The same dossier at a phone's width. And the contested-fields page, listing mosaic-freight.test's funding total."></p>

## How to read this repository

| Path | What it is |
|---|---|
| [`FACTORY.md`](FACTORY.md) | the factory: seats, how a stage runs, how bad work is caught, setup, costs, what failed |
| [`mandates/`](mandates/) | one mandate per seat, each naming its harness, model and effort |
| [`room.json`](room.json) | the judged run's room, Band's full-session download, unchanged except for 40 test-session tokens replaced with `[REDACTED]` (see below) |
| `stage-1/` … | one complete, buildable service per stage the band reached, each with its own `Dockerfile` and `RUN.md` |
| [`exams/`](exams/) | the Examiner's own exams (executable checks), each published after its stage was accepted and hashing to the `[seal]` posted before any build was graded (`SEAL.md` says how to check) |
| [`assets/`](assets/) | the demo video, the slides, and this page's images |
| [`dossier-runway.com.json`](dossier-runway.com.json) | `GET /dossiers/runway.com` from the highest completed stage, built against the live web with Nimble |

**Running a stage.** From the repository root, build the folder you want and start it, for example stage 2:

```sh
docker build -t dossier-stage-2 stage-2 && docker run --rm -p 8080:8080 -e PORT=8080 dossier-stage-2
```

`/health` answers on port 8080. From stage 2 on, the screens are at `http://localhost:8080/`: sign up, then research
a company. Research needs `NIMBLE_API_KEY` (and optionally `NIMBLE_BASE_URL`) passed to `docker run`. The band
carried `stage-1/RUN.md` forward unchanged, so the `RUN.md` in `stage-2/` to `stage-4/` still names `stage-1` in its
build command. Build the folder you mean to run. We left the band's folders as it committed them.

The git history is the band's: each seat commits under its own name (Builder, Architect, Examiner), and every commit
traces to a message in the room. We committed only the mandates and a `.gitignore` (before the run), and after it this README,
`FACTORY.md`, `room.json`, the live dossier and `assets/`.

**About `room.json`.** It is Band's full-session download of the judged room, with one change that the
participant guide prescribes. `harness check` flagged `Authorization: Bearer …` values in the seats' tool calls, so
those 40 values (165 occurrences, in 118 of the room's 5,582 messages) are replaced with `[REDACTED]`. Each was a
session token that the band's own service, running locally under test, issued to a throwaway test account. None was a
credential for any real service, and the containers that issued them no longer exist. Nothing else in the file was
changed.

The factory's source (Nap Guard, the room linter, the seats' launchers and tools, the run script) is at
[chinesepowered/hack-darkband](https://github.com/chinesepowered/hack-darkband); the judged run used commit
`defe350`.
