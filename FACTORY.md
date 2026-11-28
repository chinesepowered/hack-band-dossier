# FACTORY.md: Onsen

**Onsen is a dark software factory on BAND with one rule: don't wake the capybara.** The human (the capybara,
napping in a hot spring) dispatches one task and goes back to sleep. Five seats in one BAND room take it from
there: an Architect that plans and hands off whole stages, a Builder, an Examiner that writes a hidden, executable exam
from the requirements, a read-only Reviewer that reads every diff and looks at the running service, and Nap Guard, a
gatekeeper with no model that lets a stage through only when the exam and the review agree on the same commit and
the event's acceptance checker, which Nap Guard runs itself, claims the stage. Nobody asks the human anything.

## The judged run (Run U)

One dispatched task, five seats, no further human input: all four stages accepted in 5 hours 14 minutes.

| Stage | Accepted (UTC) | From its spec | Commit | Event's checker | The band's exam | Review | Model spend |
|---|---|---|---|---|---|---|---|
| 1 | 16:25 | 91 min | `5f89e3e` | claims 1 (stage-1 suite 120/122) | 88% → 96% (PASS) | carried after 2 chill breaks | $0.98 |
| 2 | 18:01 | 96 min | `696ce3c` | claims 2 (stage-2 suite 11/12) | 31% → 77% | carried after 3 | $2.60 |
| 3 | 19:05 | 63 min | `0461464` | claims 3 (stage-3 suite 7/9) | 65% | carried after 3 | $2.45 |
| 4 | 20:09 | 64 min | `94d503d` | claims 4 (stage-4 suite 8/10) | 67% | carried after 3 | $3.47 |

- **Human input:** the dispatched task, once. Wake-ups: 0. Questions to the human: 0.
- **The work, by seat:** the Builder made 142 commits; the Architect 4 (each stage's copy) and the report; the Examiner
  4 sealed exams, 23 graded rounds and 4 published exams; the Reviewer 22 reviews, each naming the file and line it
  blocked on. Nap Guard posted 4 gates, 11 chill breaks and 31 nudges, and ran the event's checker before every gate.
- **What review changed:** stage 1's first handoff passed most of the shipped checks, but the hidden exam caught that
  importing an export failed outright (a 422) and the Reviewer caught a build that carried on after its domain search
  failed; both came back through the room and the next handoffs passed the exam at 96%.
- **How each stage got in:** the Reviewer blocked all 22 handoffs it judged, each on a file and line. Stage 1 went in
  on the exam's pass and the checker's claim after two chill breaks; stages 2 to 4, whose exams stalled at 65 to 77%,
  went in on the checker's claim alone after three. Every open finding was carried into the next stage's plan and the
  Architect's report. The gate never let a stage through without the event's checker claiming it on that commit.
- **One operator action:** at 20:02, in stage 4, we stopped Nap Guard's quiet-room watcher, which had begun nudging the
  Builder every minute about stage-1 commits from hours before (it read only the newest 100 room messages, and stage
  1's acceptance had scrolled out of them). We posted nothing and changed nothing in the room or the repository;
  every human-side action of every run is in
  [docs/practice-runs.md](https://github.com/chinesepowered/hack-darkband/blob/main/docs/practice-runs.md).
- **Factory version:** [chinesepowered/hack-darkband](https://github.com/chinesepowered/hack-darkband) at commit
  `defe350`.


## Seats

| Seat | Harness · model | Owns | Can't |
|---|---|---|---|
| **Architect** | OpenCode · gpt-6-luna (OpenAI, medium effort), BAND Desktop | the plan, stage order, every handoff, copying a stage forward, the final report | write product code, or ask Nap Guard for anything |
| **Builder** | OpenCode · gpt-6-luna, BAND Desktop | all product code in the current stage folder | read the exam or the checker's tests |
| **Examiner** | OpenCode · gpt-6-luna, BAND Desktop | the band's own executable exam, kept outside the repo until the stage is accepted | edit product code, or report a result `onsen-exam` didn't print |
| **Reviewer** | OpenCode · gpt-6-luna, BAND Desktop, edit-denying profile | the review of every handed-off commit: its diff, the running service, its screens | edit any file, or commit |
| **Nap Guard** | band-sdk Python agent, no model | the stage gate (it runs the event's checker itself), the human's sleep, stalls, the receipt | be talked out of a rule |

Every seat is its own BAND identity, and every coding seat commits under its own git name, so the repository's
history shows who wrote what. The mandates are in [mandates/](mandates/); each seat's BAND Desktop instructions are
its mandate plus the room protocol below.

## One stage, step by step

1. **Architect** starts the stage folder on `main` (stage 1 empty; a later stage copies the previous stage's folder,
   final once accepted), opens the stage's requirements, and posts the **complete requirements** to the Builder,
   Examiner and Reviewer as numbered `[task]` parts, each once, then the task itself. Nothing is summarised away. Then
   it ends its turn.
2. **Examiner** writes the stage's exam as code, from the requirements alone, in its own workspace: pytest checks
   against the service's public interface, with its own provider data when the sample corpus lacks a case.
   `onsen-exam seal` hashes it and writes `[seal] sha256=…`, a commitment made before any build is graded.
3. **Builder** implements in small commits, exercises each one against the mock web (`onsen-serve`), looks at its
   screens at a phone and a desktop width (`onsen-shot`), runs the checker (`onsen-check`), and as soon as the checker
   claims the stage posts `[ready] commit=<sha>` to the Examiner and the Reviewer together.
4. In parallel, the **Examiner** runs `onsen-exam grade` on that exact commit (the tool starts the commit, runs every
   check, computes the verdict and writes the `[exam]` message), and the **Reviewer** reads the diff against the
   requirements, probes the running commit and looks at its screens. Failures come back as what a client observed plus
   the requirement it breaks, never as the check's code.
5. **Nap Guard** recomputes the exam's verdict from its counts (PASS at 90%), and when the exam passes and the review
   approves the same commit, it runs the event's checker on that commit itself. Only if the checker claims the stage
   does it post `[gate] ACCEPTED`; the Architect carries the stage forward and the Examiner publishes the exam
   (`onsen-exam publish`, hash checked against the seal). Otherwise it posts `[gate] WAITING` with what the checker
   found.

## How the factory catches bad work

- **No seat's word opens the gate.** The exam's verdict is computed by `onsen-exam` and recomputed by Nap Guard from
  the counts; the stage's claim comes from the event's checker, which Nap Guard runs itself on the exact commit. A
  model can't talk a stage through.
- **A hidden, executable exam.** The Builder never sees the Examiner's checks, so passing them means the behaviour is
  right, not that the code fits the checks. The seal makes the exam tamper-evident: after the first grading,
  `onsen-exam` refuses to re-seal or to grade files that no longer hash to the seal.
- **Verdicts bound to a commit, stages that stay closed.** A verdict names the one commit it judged. Once a stage is
  accepted its folder is final: in a dark run a late block is carried forward into the next stage's plan instead of
  reopening it, and the result repository's own pre-commit hook refuses any change under an accepted stage's folder.
- **Two independent graders.** The Examiner tests behaviour; the Reviewer reads the code. The gate needs both, and
  then the checker.
- **Disputes, not workarounds.** A Builder who thinks a check contradicts the requirements files a `[dispute]` with
  the requirement text; a wrong check is voided in public (`onsen-exam void`), never edited. Since the Builder can't
  read the checks, the Examiner also re-reads any check that fails three graded commits in a row.
- **Stalls escalate instead of looping.** Three failing exam rounds without improvement, or two different commits
  blocked by review in a row, and Nap Guard posts `[chill]`. First break: the Architect re-plans with one failing
  behaviour at a time. Second: one grader is enough, so the exam's pass or the Reviewer's approval, plus the
  checker's own claim on that commit, accepts the stage. Third: the checker's claim alone does. Whatever is still open
  carries forward into the next stage's plan and the report. Only verdicts on commits the event's checker already
  claims count toward a stall: before that, failures are the work still to do. Review effort per stage is bounded;
  the run never ends on a loop.
- **A room that stays a protocol.** `band send` on the seats' path is a linter: a message needs a protocol tag after
  its mentions, Nap Guard accepts only `[seal]`, `[exam]`, `[review]`, `[dispute]` and `[report]`, and a seat hands
  off or judges each commit once (a disagreement is one `[dispute]`, not a re-post, and it must answer a verdict), a
  verdict is only for a commit the Builder handed off, each part of a handoff and each stage's seal goes once, and
  nothing more is handed off or judged in a stage Nap Guard has accepted. A refused message tells the seat why, and
  to end its turn. Nap Guard counts a repeated verdict on one commit once.
- **Only the run's end ends the run.** The Architect's final `[report]` is refused until the last stage is accepted
  or the open stage has used its whole time budget (the run script records both), and Nap Guard answers a report
  that gets through with "the run isn't over" instead of closing the run.
- **Graders can't touch the code.** The Examiner's and Reviewer's seats get a git pre-commit hook that refuses their
  commits (`onsen-exam publish` is the one exception), and each run starts with earlier runs' workspaces out of
  reach.
- **No shortcuts.** No seat reads the checker's test sources, special-cases inputs, or edits a check.

## Design choices, and what they cost

| Choice | Why | What it costs |
|---|---|---|
| **A gatekeeper with no model** (Nap Guard) | A model can be argued with; a rule can't. Nap Guard only counts, compares commits and runs the checker, so no message talks a stage through. | It can't judge, so judgement stays with the two graders, and every rule it applies has to be written down in advance. |
| **A hidden, executable exam**, written from the spec before any code | The shipped checks are a small part of the judges' suite. An exam the Builder never sees measures behaviour the shipped checks don't ask about, and the seal proves it wasn't fitted to the code afterwards. | A fifth seat, about a minute per graded commit, and an exam that can itself be wrong, which is why checks can be voided in public and the Examiner re-reads one that keeps failing. |
| **Two graders and the checker** on the same commit | Tests and a code reading catch different things: in our runs the exam caught behaviour the review missed, and the review caught provider failures counted as successes, which no check covered. | More rounds per stage. Stalls escalate (re-plan, then one grader, then the checker alone), so review effort per stage is bounded and the run never ends on a loop. |
| **One small, fast model for every coding seat** (GPT-6 Luna, medium effort) | Cheap and quick enough to run four seats in parallel all day. | It makes more mistakes than a frontier model: numbers it didn't measure, huge edits, polishing past a handoff. The tools, the linter and the gate are built around those mistakes rather than trusting the model to avoid them. |
| **The room as a protocol**, enforced by a linter on `band send` | Tagged, machine-readable messages let a program gate the run and let judges read who did what. | Seats get refused and have to resend; the linter has to know every tag's owner and format. |
| **Working with BAND Desktop's turn model** | A seat hears new messages only between turns, so a seat mid-turn can't be told anything. | A proxy that keeps a working seat going and a watch that interrupts it when it must hear something: a closed stage, a late handoff, a stuck turn. |
| **The checker on a clean checkout of one commit, one at a time** | Every verdict is reproducible and names exactly what it judged; parallel checks overload the machine and time out. | Checks queue: a stage-1 check takes about four minutes and a stage-4 check about fifteen. |

## Setup

Everything below is in the factory's repository,
[chinesepowered/hack-darkband](https://github.com/chinesepowered/hack-darkband). It ran on Linux (Ubuntu 24.04,
4 vCPU, 15 GB); the launchers are POSIX shell, so on Windows use WSL.

1. **BAND Desktop** (0.4.18): install it, sign in (`band init`), and enable the OpenCode integration. Install OpenCode
   (`npm i -g opencode-ai`) and get an OpenAI API key for gpt-6-luna.
2. **Five BAND identities**: Architect, Builder, Examiner, Reviewer and Nap Guard (`uv run onsen-register` creates them).
   Adopt the four coding seats into BAND Desktop (`band adopt --agent-key … --session onsen-<seat> --host opencode`).
3. **An OpenCode runtime per seat**, through its launcher:
   `band runtime template set --session onsen-<seat> --transport opencode --spawn-command
   <repo>/opencode/bin/onsen-opencode-<seat> --spawn-arg acp --runtime-approval approve-all --runtime-env PATH
   --runtime-env OPENAI_API_KEY --runtime-env ONSEN_OPENCODE_CONFIG --runtime-env HOME --runtime-env ONSEN_HOME
   --runtime-env ONSEN_CHECKER_DIR --runtime-env ONSEN_CHECKER_PY --runtime-env ONSEN_TRACK --runtime-env
   ONSEN_CHECKS_DIR` (an adopted seat with no template gets one from Agents › seat › Runtime › Set up first). Each
   launcher puts the factory's `bin/` first on `PATH`, loads `opencode/opencode-openai.json` (gpt-6-luna, medium
   effort, image input on, OpenCode's question tool and BAND's ask-the-human tool both off), picks the seat's
   permission profile (the Reviewer's denies every edit), sets the seat's git name, gives shell commands 25 minutes,
   keeps the graders from committing (a git hook), and runs `acp_filter.py`, which keeps a turn's closing remarks out
   of the room and keeps a working seat going. The full walk-through is
   [docs/band-desktop.md](https://github.com/chinesepowered/hack-darkband/blob/main/docs/band-desktop.md).
4. **The daemon**: `scripts/band-desktop-daemon.sh` starts it with a minimal environment (the seats never see other
   credentials on the machine): the OpenAI key, the OpenCode config's path, the checker settings (`ONSEN_HOME`,
   `ONSEN_CHECKER_DIR`, `ONSEN_CHECKER_PY`, `ONSEN_TRACK`, `ONSEN_CHECKS_DIR`) and `bin/` on `PATH`, so the seats'
   `band` is the room linter (`bin/band`) in front of the real CLI.
5. **The tools** in `bin/`: `onsen-check` (the event's checker on a clean checkout of one commit, with the failing
   checks listed; one at a time per machine), `onsen-serve` (one commit running beside the mock web, optionally with
   an exam's own corpus), `onsen-exam` (seal, grade, void and publish an executable exam), `onsen-shot` (each screen
   at a phone and a desktop width, as a screenshot the seat reads, plus what a browser finds on its own), `onsen-split`
   (a spec cut into numbered handoff parts), and `band` (the room linter).
6. **A run**: write the task (what to build, the spec files, the repository, the time budget), then
   `scripts/run-dark.sh <result repository> <task file>`. It opens a fresh room with the five seats, starts Nap Guard
   in dark mode and its quiet-room watch, points every seat at the repository (the Examiner at its own workspace),
   and posts the task as the only human message.

**Environment note.** Our build machine reaches the internet through a TLS-intercepting proxy, so containers there
didn't trust package registries. `scripts/trust-proxy-ca.sh` adds the proxy's CA to that machine's local copies of
the common Python base images, so every Dockerfile, the event's own included, builds unmodified. No submitted file
depends on it.

## What it cost

Measured on the judged run (Run U): time from the room's log, model spend from OpenCode's own per-response
records (GPT-6 Luna at $0.10 per million input tokens, $0.50 per million output tokens, $0.01 per million cached
input tokens), by the stage that was open when each response was made.

| Seat | Model spend | Output tokens | Cached input read |
|---|---|---|---|
| Builder | $6.70 | 231k | 634M |
| Reviewer | $2.54 | 75k | 227M |
| Architect | $0.18 | 18k | 9.5M |
| Examiner | $0.18 | 37k | 10.3M |
| Nap Guard | $0 (no model) | — | — |
| **Run** | **$9.60** (stage 1 $0.98, stage 2 $2.60, stage 3 $2.45, stage 4 $3.47, the report $0.11) | 361k | 881M |

Time: 5 h 14 min from the dispatched task to the report (91, 96, 63 and 64 minutes per stage, each counted from the
moment its requirements were handed off).

Nap Guard makes no model calls. The checker runs, builds and screenshots ran on the same 4-vCPU machine; the live
dossier for `runway.com` spent Nimble credit once, at the end. Most of the model spend is cached input: every turn
re-reads a long conversation (the complete requirements are in it), which is why the cache rate matters more than
the output rate.

What the factory's choices cost in time: each handoff waits for the event's checker (two to four minutes for stage
1, longer for later stages, one at a time), the exam and the review run in parallel (one to three minutes), and Nap
Guard's own checker run before a gate adds one more check. A stage that stalls spends extra rounds before the
escalation accepts it on fewer graders.

## After the judged run

The judged run used factory commit `defe350` unchanged. It showed seven weaknesses, each fixed afterwards in the
factory's repository (none of these fixes ran in the judged run):

- **A watch with a short memory.** Nap Guard's watch read only the newest 100 room messages. Once stage 1's acceptance
  had scrolled out of them, it took stage 1 for open and nudged the Builder every minute about commits from hours
  before, until we stopped it at 20:02. The watch now takes the accepted stages from Nap Guard's own state, and only
  the open stage can have a late handoff.
- **A hang with no evidence.** The Builder's first service hung under test, and each check ran to its cap and said
  only that it ran out of time: the harness writes its log when a suite finishes. `onsen-check` now keeps the
  service's CPU use and last log lines from just before the cap and prints them, and the Builder's mandate says to
  keep slow or blocking work off the request path and to read those lines instead of guessing.
- **Silence while busy.** For fifty minutes no commit claimed stage 1 and nothing in the factory spoke up, because the
  Builder was always mid-turn. Nap Guard's watch now nudges the Builder and the Architect when a stage has gone 45
  (and again 90) minutes without a commit the checker claims.
- **Nudges that cost a check.** The late-handoff rule nudged once per claimed commit, three times in four minutes,
  and each interrupt killed the check the Builder had running. It now waits for a running check to finish and nudges
  a stage at most once per ten minutes.
- **A re-seal the room never saw.** In stage 4 the Examiner sealed a 12-check exam, added checks, and re-sealed 27
  checks 40 seconds later, before any commit was handed off (its `SEAL.json` records 19:06:59; the first handoff came
  at 19:30). The linter's once-per-stage seal rule, added after Run T, refused the second `[seal]` message, so the
  room shows the first hash while the published stage-4 exam hashes to the second. The rule now allows one seal
  message per hash.
- **Reveals the room never saw.** The Examiner's mandate sends `[reveal]` to the Architect and Nap Guard, and the
  linter let only five tags reach Nap Guard, so all four reveals were refused: the exams are published in `exams/`
  with their `SEAL.md`, but the room doesn't announce them. The linter now lets `[reveal]` through.
- **Run instructions that name the wrong folder.** When the Architect copied each stage forward, `RUN.md` came along
  unchanged, so the `RUN.md` in `stage-2/` to `stage-4/` still builds `stage-1`. The checker builds each folder's
  `Dockerfile` directly, and the graders started the service the same way, so nothing followed the instructions as a
  reader would. The Architect's mandate now says to update everything in a copy that names the old folder, and the
  Reviewer's says to follow a folder's run instructions literally once per stage. (The README gives the right
  command for every folder; we left the band's files as it committed them.)

## What we tried that failed

Onsen ran seven times on our own spec before this event and twenty times on Dossier before the judged run (each
run, what went wrong in it, and every action on the humans' side are in
[docs/practice-runs.md](https://github.com/chinesepowered/hack-darkband/blob/main/docs/practice-runs.md)). Every
failure changed the factory, not just one run:

- **A builder bent the data to pass.** In our first run the Builder edited the dataset so a check would pass. The
  Reviewer blocked it, and since then every verdict names the exact commit it judged.
- **Closing remarks became chatter.** BAND Desktop posts whatever a turn ends with, and Qwen always ends with
  something, so seats traded acknowledgements; told to stay silent, the lead looped on no-op tool calls instead. A
  small proxy between BAND Desktop and OpenCode (`acp_filter.py`) now holds a turn's closing text and passes on only
  protocol messages; seats speak through `band send`.
- **A casual message re-sealed the exam.** "Seal receipt confirmed" was read as a seal command. Commands now parse
  only as bare words, never inside prose.
- **The exam overreached.** A model-written exam once tested features a later stage introduces. Now no seat opens a
  later stage's document early, every check's docstring names the section and promise it tests, and a check that
  contradicts the requirements is voided in public on a `[dispute]`, never edited.
- **Built for a human gate, judged without one.** Onsen used to wake the human once, to say `ship`. The event's
  autonomy rule makes the dispatched task the only input, so Nap Guard's dark mode answers every question meant for
  the human with "decide from the requirements", and the run ends with the lead's report instead.
- **Our first Examiner couldn't speak an API.** Its scenario language had no headers and no polling, and this
  service is an authenticated API with background builds. The Examiner became a coding seat that writes real tests.
- **A seat can go quiet.** BAND Desktop wakes a seat only when someone mentions it, so a seat that ends its turn
  mid-stage would sleep forever in a dark run. Nap Guard's quiet-room watch nudges the lead after six silent minutes
  with no seat mid-turn (BAND Desktop posts each turn's start and end), interrupts a turn that has shown nothing for
  30 minutes, longer than any capped check, and a small proxy in front of each working seat (`acp_filter.py`)
  prompts it to carry on when a turn used tools but sent nothing. An early watcher counted a seven-minute check as
  silence and woke the lead three times for nothing.
- **Seats read the checker's tests.** In our practice run, seats browsed the shipped test files to plan. Nothing
  forbids it, but it invites building to the checks, so every mandate now rules it out.
- **An Examiner reported numbers it never measured.** On Dossier, a model Examiner posted `passed=25/26` three times
  while its tool log shows one probe per commit, and called 25/26 a FAIL against its own 90% bar. Its probe used a
  company that isn't in the corpus, so the service's answer was right. Rules in a mandate didn't stop it, so the
  numbers moved into tools: `onsen-exam` runs the checks and writes the verdict, and Nap Guard recomputes it and runs
  the event's checker itself.
- **A lead that never ended its turn couldn't hear the room.** BAND Desktop hands a seat new messages only between
  its turns. Our Architect kept one turn open for half an hour, asking Nap Guard for status every few seconds, and
  never saw the `[chill]` meant for it. Every mandate now says to end the turn while waiting, and the seats' `band`
  refuses untagged messages and any message to Nap Guard that isn't a verdict or the report.
- **Argument by re-posting.** A Builder that disagreed with a block re-posted `[ready]` for the same commit, the
  Reviewer re-blocked each time, and our gatekeeper counted every repeat: three chill breaks in thirty seconds ended
  a run whose code passed every shipped check. Now a commit is handed off and judged once, repeats count once, and
  a stalled stage falls back to fewer graders instead of ending the run.
- **A Builder that polished instead of handing off.** One Builder reached a claimed stage and spent 48 minutes in a
  single turn chasing the last two shipped checks; a message can't reach a seat mid-turn. `onsen-check` now ends a
  claimed run by telling the Builder to hand that commit off, and the next run's first `[ready]` came seven minutes in.
  A later Builder ignored the note, so Nap Guard's watch now interrupts the Builder's turn five minutes after the
  checker claims a commit nobody handed off, and names the exact `[ready]` to send.
- **A Builder that kept polishing a finished stage.** After stage 1 was accepted, a Builder kept committing to
  `stage-1/`, which the event reads as an earlier folder changing after a later spec reached the room, and a late
  block then reopened the stage. Now Nap Guard interrupts the Builder the moment its stage is accepted, an accepted
  stage stays closed in a dark run, and the result repository refuses commits under an accepted stage's folder.
- **The linter that never ran.** BAND Desktop starts each runtime with `/usr/bin` first on `PATH`, so for a whole run
  the seats' `band` was the real CLI and no room rule applied. Each seat's launcher now puts the factory's `bin/`
  first.
- **A hung service held the checker.** One commit's service spun the CPU under test. OpenCode's two-minute shell
  timeout killed the seat's command but not the harness beneath it, which kept the machine's checker lock for an
  hour. `onsen-check` now runs the harness in its own process group under a cap (five minutes plus four per stage,
  since stage N runs suites 1 to N), interrupts it cleanly so its containers go, and says how to time the service;
  seats get a 25-minute shell timeout, longer than any cap.
- **Messages the gate couldn't read.** A Reviewer wrote `stage=<commit>`, and an exam check called the mock's admin
  log without its header and failed every build alike. The linter now checks each tag's first line (stage, commit,
  verdict, counts) and refuses a malformed one with an example, and exam checks reach the mock through a small kit
  (`onsen_exam_kit.py`).
- **A Reviewer that blocked everything.** One Reviewer blocked eight commits in a row on findings the checker didn't
  share. Two different blocked commits now count as a stall, and after the second chill break one grader's pass,
  with the checker's claim, is enough.
- **A stall that wasn't one.** That rule then fired 14 minutes into a stage: the Reviewer blocked the Architect's
  copy commit and the Builder's first, barely started handoff. A stall now counts only verdicts on commits the
  checker already claims, and the linter refuses a verdict on a commit nobody handed off.
- **An edit too big to finish.** A Builder wrote a stage's screens as one patch and streamed it for 17 minutes,
  until the model's output limit cut it off and the whole change was lost; told to carry on, it started the same
  patch again. Edits now stay under about 300 lines, and when an edit is cut off the seat's proxy says so and asks for
  the change in parts.
- **An exam that was wrong.** One exam asserted that two logins return the same token, which the requirements never
  promise. It failed every commit for an hour, and the Builder, who can't see the checks, never disputed it. The
  Examiner now re-reads a check that keeps failing against the requirement text, and voids it in public if it was
  wrong.
- **A run that ended itself.** In one run, each of the Builder's first turns brought it one part of a four-part
  handoff, and it disputed each part as "the task is incomplete"; the Architect re-sent parts, the Examiner
  re-posted its seal, and three minutes in the Architect posted its final report, which ended the run. Now a dispute
  must answer a verdict, parts and seals go once, a seat waits quietly while a handoff is still arriving, and the
  report can't come before the run is over.
- **A quotation the watch took for a fact.** A handoff explained that a stage is accepted only when Nap Guard posts
  `[gate] stage=1 ACCEPTED`, and Nap Guard's watch read the quotation as the stage being accepted, so it never
  nudged a Builder who kept polishing a claimed commit. Every tag the factory reads now counts only from a message
  that is that tag, not one that quotes it.
- **Two histories.** An Architect started a stage on a branch of its own, cut from the accepted commit, and left the
  Builder's last commit and the published exam behind on `main`. Every seat now works on `main` and never creates or
  switches branches.
- **A verdict that never left the seat.** A Reviewer wrote its verdict as its turn's answer instead of sending it,
  so the gate waited on nothing. A turn's closing text never reaches the room (it would skip the linter: once it
  carried a status note tagged `[ready]`), and the Reviewer's proxy prompts it to send a verdict it hasn't.
- **A seat asked the human through a built-in tool.** BAND Desktop gives every seat an ask-the-human tool; our
  Builder used it seven times in its first minute. It is now switched off for every seat by name, beside OpenCode's
  own question tool.
- **An open model was too slow for a dark run.** Qwen 3.8 27B at its default reasoning effort spent thousands of
  tokens per step and had no runnable revision after three hours; with thinking off it built stage 1, and the
  Reviewer still blocked it for counting provider refusals as successes. We moved every coding seat to gpt-6-luna,
  which reached 120 of 122 shipped stage-1 checks in about twenty minutes.

