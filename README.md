# Corvint (adtech-agents v0)

Corvint is a multi-agent system that audits AppLovin MAX ad SDK integrations in iOS and Android
apps. The Audit Agent reads an app's dependencies, manifests and source and reports integration
defects with file and line citations (missing mediation adapters, an outdated SDK, ads that are
never loaded or reloaded, missing delegates, initialization at the wrong time, privacy settings).
The AdMon Agent checks the code against the publisher's MAX account (SDK key, ad unit IDs, enabled
networks), and the Integration Agent fixes the findings in a copy of the code. You talk to it in
the terminal with `adtech chat`.

This README gets you from a fresh clone to a running agent and a reproduced evaluation. Sections 1
to 5 are all you need for the audit and the evaluation; sections 6 to 8 are optional.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) and an OpenAI API key. One audit of a test app takes about
20 seconds and a few cents:

```bash
git clone https://github.com/thomasmso/corvint.git && cd corvint
uv sync
cp .env.example .env    # then set OPENAI_API_KEY=sk-... in .env
uv run adtech audit --repo tests/fixtures/ios_swift_max_ad_delegate_missing
```

It prints a JSON report whose finding should be `MAX-AD-DELEGATE-MISSING`: the rewarded ad in
`PuzzleQuest/Ads/RewardedAdController.swift` never gets its delegate set. To reproduce the paper's results, see
[Reproducing the paper](#reproducing-the-paper).

## 1. Prerequisites

| Needed for | What |
| --- | --- |
| Everything | macOS or Linux, `git`, [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you) |
| The agent and the evaluation | An OpenAI API key with access to `gpt-5.6-luna` (the openai-agents default model) |
| Pull requests (optional) | A GitHub account and your own GitHub App (section 6) |
| Build check before pull requests (optional) | macOS with Xcode and CocoaPods (`brew install cocoapods`) |
| Regenerating fixtures (optional, rarely) | XcodeGen (`brew install xcodegen`) |

Install uv if you don't have it:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh    # or: brew install uv
```

## 2. Install

```bash
git clone https://github.com/thomasmso/corvint.git
cd corvint
uv sync                  # creates .venv with Python 3.12 and every dependency from uv.lock
```

Check that the install works (no API key needed, takes a few seconds):

```bash
uv run pytest
```

All tests should pass. They use fake models and a fake GitHub, so they make no network calls to
OpenAI or GitHub.

## 3. Configure the API key

```bash
cp .env.example .env
```

Open `.env` and set `OPENAI_API_KEY=sk-...`. `adtech` reads `.env` from the directory you run it
in; variables exported in your shell take precedence. `.env` is git-ignored; never commit it.

Optional: set `OPENAI_DEFAULT_MODEL` (in `.env` or your shell) to try another OpenAI model; the
default is `gpt-5.6-luna`. The paper's Harbor runs pick the model with `-m` instead (section 5).

Leave `GITHUB_APP_ID` and `GITHUB_APP_PRIVATE_KEY_PATH` empty unless you set up pull requests
(section 6). Tracing to the OpenAI dashboard is off, because traces would contain the audited code.

## 4. Run the agent

### Chat (the main interface)

```bash
uv run adtech chat
```

Corvint asks which project to look at. Give it a local directory or a GitHub URL. To try it
without any app of your own, use one of the test apps in this repository, for example one where the
Google AdMob adapter is missing:

```text
> tests/fixtures/ios_swift_max_network_missing_admob
```

It prints each step while it works ("Reading the dependency and configuration files…", "Searching *.swift for
…"), then explains the findings and offers a pull request. Opening one needs section 6; without
it, the agent explains why it can't. Type `exit` or press Ctrl-D to quit. Add `--verbose` to see
every model turn, tool call, token count and HTTP request.

An audit takes about 10 to 20 seconds and a dozen or so model calls.

### One audit, as JSON

```bash
uv run adtech audit --repo tests/fixtures/ios_swift_max_ad_delegate_missing
```

Prints the report: a summary, the findings (rule id, severity, evidence with file and line range),
and any findings the citation check rejected. `--repo` may also be an Android app (Gradle), e.g. a
real-world case checked out with `uv run python -m tests.real_world checkout <case> --out <dir>`.

`--auditor` picks which auditor runs, for comparing them (also on `adtech eval`):

- `platform` (default): the iOS or the Android MAX Audit Agent, with that platform's procedure and
  rule wording; a repository with both platforms gets one audit per platform, merged.
- `consolidated`: one auditor with both procedures and both wordings.
- `baseline`: "find any MAX integration errors", with code search, the bare rule ids (each with
  the subject format the grader matches) and our own requirements no model could know (the newest
  SDK versions, the required Google and Unity Ads adapters, a consent flow); no procedure, no rule
  titles or descriptions and no `inspect_app_project`, to measure what the model brings on its own.
- `baseline-inspect`: the baseline plus `inspect_app_project` as the first call, to measure what
  the deterministic inspection adds on its own.

## 5. Reproduce the evaluation

The evaluation runs the auditor on every case in `tests/evals/cases.jsonl` and scores its
findings against the expected ones.

```bash
uv run adtech eval
```

**This calls the model for every case and costs money** (50 audits per run, each about a dozen
model calls; the token count of each audit is logged). It takes roughly 10 to 15 minutes. It
prints one row per case and the totals (numbers below are illustrative):

```text
case                                      tp  fp  fn
ios_swift_max_clean                  pass   0   0   0
ios_swift_max_ad_load_missing        FAIL   0   0   1
    missed: MAX-AD-LOAD-MISSING (interstitial)
...
passed=36/50 precision=0.88 recall=0.82 false_positives=5
```

and writes everything (per-case pass/fail, misses, false alarms, each full report) to
`eval-results/<date-time>.json` (git-ignored).

### What the suite contains

- 50 cases, one per generated Xcode test app in `tests/fixtures/` (fixture data: realistic but
  invented apps, never real publisher code). 13 cases are clean apps that must produce no
  findings; the rest each plant one or more defects, in Swift and in Objective-C, including
  larger apps and decoys such as a reload in a function that is never called.
- Each case names the expected findings (rule id, optional subject such as "interstitial", and
  the files a correct citation may point to) and optional acceptable extras.
- Versions and SKAdNetwork IDs come from the saved `tests/evals/reference_data.json`, not the
  live APIs, so a new AppLovin release does not change the scores.

### How it is scored

The grader is code, not an LLM judge (`src/adtech_agents/scoring.py`):

1. Before scoring, every cited file and line range is checked against the fixture; findings citing
   nothing real are dropped (`validate_findings` in
   `src/adtech_agents/workflows/audit_max_integration_workflow.py`).
2. A reported finding matches an expected one if the rule id is the same, the expected subject
   appears in its subject, and at least one cited file is an expected file (`_matches`). Line
   numbers and wording are not compared.
3. Each expected finding claims at most one reported finding (true positive) or counts as missed
   (false negative). Leftover findings are false positives unless they match an acceptable extra.
   A case passes with no misses and no false positives.
4. Precision and recall are totals over the suite.

### Matching the earlier fixture results

These are the development set's numbers (generated iOS test apps); the paper's main results are
the real-world Harbor runs in [Reproducing the paper](#reproducing-the-paper).

- **The development set's 49 cases** are all of the current cases except
  `ios_swift_max_network_missing_admob`, which was added afterwards. To compare, leave that row
  out of the totals (the JSON file has per-case `tp`, `fp` and `fn`).
- **Expect noise.** Identical runs of the same prompt differed by up to five passed cases. The paper
  reports three runs per configuration; run `adtech eval` three times and compare means, not
  single runs. For the prompt of step 5 of the ablation the three runs passed 36, 37 and 33 of 49
  (precision 0.85, recall 0.80). The current iOS prompt adds the AdMob app ID, ad show and
  duplicate ad unit rules, shared with Android, and has not been measured yet.
- **The ablation** (`tests/evals/ablation.md`) describes each prompt and tool change, the scores
  of its three runs, which cases fail most and the answer leak that was found and fixed. Each
  step was run in a separate copy of the repository; the steps are not separate commits, so only
  the current prompt is reproducible directly from this checkout.

### Through Harbor

[Harbor](https://harborframework.com) runs each case in its own Docker container, also for the
real-world cases, which `adtech eval` does not run. Each case becomes a task: the app at `/app`,
and a verifier that scores the report with the same grader. It writes two rewards between 0 and 1:
`reward`, the share of the case's findings that are right (hits / (hits + misses + false
positives), 1 for a clean case reported clean), and `passed` (1 when the case passes). Harbor shows
the mean of each over the trials. Corvint runs as an installed agent: Harbor installs this checkout
into the container and runs `adtech audit` there with the saved reference data. Needs Docker.

```bash
uv sync --group harbor
uv run python -m tests.harbor_eval export --suite real-world --out harbor-tasks/real-world
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
    -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform -n 4
```

`--suite fixtures` exports the fixture cases; `--case <id>` (repeatable) exports only those. The
tasks are generated from the cases each time (a real-world task is about 88 MB) and git-ignored.
Each task's `solution/` holds the expected findings as a report: `harbor run -a oracle` (no model
calls) must score 1 on every task, which checks the verifier and the cases.
**Each trial calls the model and costs money**, like `adtech eval`. A Harbor run tests one agent,
so run it once per `--ak auditor=…` to compare auditors; `-m openai/<model>` picks the model.
Each trial records the model, its tokens and `cost_usd`; `tests/evals/model_costs.md` estimates
the cost per model and lists the planned model runs.
Results go to `jobs/` (`harbor view jobs`); each trial keeps the report, the audit log and the
verifier's `score.json` with the misses and false positives.

`--suite board` exports the real-world cases for an audit with the message board: each task also
holds the case's MAX account at `/max/account.json`, outside `/app`, and `--ak board=true` makes
the agent start the mock MAX API on it in the container and audit with AdMon on the board
(`--ak admon_model=<model>`, default `gpt-5-nano`; the board is saved as the trial's
`board.jsonl`). Its cases also expect what only the account shows: the forks ship Google's sample
AdMob app ID, so most expect `MAX-ADMOB-APP-ID-MISMATCH`, and a missing adapter is also a network
the account enables without one (`MAX-NETWORK-NOT-INTEGRATED`). Eighteen cases are only in this
suite, as their defect is in the account or in an ID only the account can check: a network the
account disables (`MAX-NETWORK-NOT-ENABLED`) or enables without an adapter, a hardcoded ad
unit ID that is right, of the wrong format or platform, disabled or unknown
(`MAX-AD-UNIT-MISMATCH`), and a hardcoded SDK key that is not the account's
(`MAX-SDK-KEY-MISMATCH`). `spd_android_max_multi_board` has five defects at once, four of them
only in the account, for one audit to catch together; `spd_android_max_multi_fixable` has three
with one-line fixes (the wrong SDK key, no mediation provider, no first interstitial load). To
check a key, the auditor sends it to AdMon over the board, and AdMon's `check_sdk_key` compares
it with the account's. Each trial costs the audit plus AdMon's answers:

```bash
uv run python -m tests.harbor_eval export --suite board --out harbor-tasks/board
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/board \
    -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform --ak board=true -n 4
```

`--suite admon` exports the AdMon suite (`tests/harbor_eval/admon_cases.py`): 27 questions and
claims about the MAX account, some on a changed account (an ad unit or network disabled), each
with an exact answer. The task holds the account instead of an app; `AdMonAgent` starts the mock
MAX API on it in the container and asks AdMon. The reward is the share of the case's checks that
pass (the verdict of a claim, values the answer must state, the SDK key it must not reveal):

```bash
uv run python -m tests.harbor_eval export --suite admon --out harbor-tasks/admon
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/admon \
    -a tests.harbor_eval.agent:AdMonAgent -m openai/gpt-5-nano -k 3 -n 8
```

The task instruction lists the rule ids and the report format, so other Harbor agents can be
scored on the same tasks.

### Reproducing the paper

The paper's results are Harbor runs on the 53 real-world holdout cases (26 on Shattered Pixel
Dungeon for Android, 27 on Mindustry for iOS). Needs Docker and `uv sync --group harbor`. Export
the tasks once, and check them with the oracle (free, must score 1 on every task):

```bash
uv run python -m tests.harbor_eval export --suite real-world --out harbor-tasks/real-world
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world -a oracle -n 4
```

Then one run per configuration. `-k` is the number of trials per case, `-n` how many run at once:

```bash
# RQ1 and RQ2: the full auditor on two models, 3 trials per case
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
    -a tests.harbor_eval.agent:CorvintAgent -m openai/gpt-6.2-astra --ak auditor=platform -k 3 -n 4
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
    -a tests.harbor_eval.agent:CorvintAgent -m openai/gpt-5-nano --ak auditor=platform -k 3 -n 4

# RQ3: the guidance ablation on Astra, 1 trial per case (the full rung is the RQ1 run)
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
    -a tests.harbor_eval.agent:CorvintAgent -m openai/gpt-6.2-astra --ak auditor=baseline -k 1 -n 4
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
    -a tests.harbor_eval.agent:CorvintAgent -m openai/gpt-6.2-astra --ak auditor=baseline-inspect -k 1 -n 4

# RQ2: AdMon on Nano, 27 account questions, 3 trials each
uv run python -m tests.harbor_eval export --suite admon --out harbor-tasks/admon
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/admon \
    -a tests.harbor_eval.agent:AdMonAgent -m openai/gpt-5-nano -k 3 -n 8
```

**Approximate cost** (the paper's runs): Astra about $0.29 per Android trial and $0.41 per iOS
trial, so about $55 for the 3-trial run and $10 to $15 for each 1-trial ablation; Nano about $1
for its 3-trial run. Compare the job's mean `reward` and `passed` with the paper's tables
(`harbor view jobs`, or the panel). Expect a few trials of noise between runs.

The paper also reports a version of the Android scores that counts one extra finding as right: the
clean Shattered Pixel Dungeon integration consumes its interstitial frequency cap even when no ad
is shown, a real revenue leak the auditor reports as `MAX-OTHER (interstitial-frequency-cap)`.
Harbor scores it as a false positive; the paper's "leak counted" columns do not.

## 6. Optional: pull requests through a GitHub App

Corvint never edits your checkout. To install pods it works in a temporary copy, edits only the
`Podfile` (and, for the AdMob adapter, adds a placeholder `GADApplicationIdentifier` to the app's
`Info.plist`), builds it, and opens a pull request through a GitHub App you own. You need a
repository with an iOS app that uses CocoaPods; the easiest is to fork the test app
[thomasmso/cs329z-test-app](https://github.com/thomasmso/cs329z-test-app), which is missing the
Google adapter.

One-time setup:

1. Create a GitHub App at <https://github.com/settings/apps/new>: any name and homepage URL; under
   Webhook, untick **Active**; Repository permissions: **Contents: Read and write** and **Pull
   requests: Read and write** (Metadata read-only is added automatically); "Only on this
   account".
2. On the app's page, note the **App ID** and click **Generate a private key**. Save the `.pem`
   outside the repository, e.g. `~/.config/corvint/github-app.pem`.
3. Click **Install App** (left menu) and install it only on the repositories it may open pull
   requests in, e.g. your fork of the test app.
4. In `.env`: `GITHUB_APP_ID=<App ID>` and `GITHUB_APP_PRIVATE_KEY_PATH=<path to the .pem>`.

Then either ask for the pull request in the chat (give it your fork's URL), or run it directly:

```bash
uv run adtech install --repo https://github.com/<you>/cs329z-test-app --pod AppLovinMediationGoogleAdapter
```

`--repo` also accepts a local clone whose `origin` is on GitHub. The pull request starts from the
default branch on GitHub, so uncommitted local changes are not included.

The private key and tokens never reach the model. Each run asks GitHub for a one-hour token
limited to that one repository; git gets it through environment variables, not the command line
or `.git/config`.

### Build check

Before each pull request, Corvint runs `pod install` and then `xcodebuild build` of the project's
only scheme for `generic/platform=iOS Simulator`, with code signing off, in the temporary copy.
The pull request states the result:

- **succeeded:** it compiles for the simulator. Nothing was run or tested on a simulator or device.
- **failed:** the pull request is a draft and includes the compiler's error lines.
- **skipped:** Xcode or CocoaPods is not installed, or the project has several `.xcodeproj` files
  or schemes. The pull request says to build it yourself.

The first build of a project downloads and compiles every pod and can take several minutes;
later ones take seconds. A Podfile is Ruby and build phases are scripts, so the build runs the
repository's own code on your machine: only point Corvint at repositories you trust. The build
gets a minimal environment (`PATH`, `HOME`, locale; no API keys or GitHub App settings).

## 7. Optional: the mock MAX API

A stand-in for AppLovin's MAX management API, which the AdMon agent calls: one
account's apps, SDK key, AdMob app IDs, ad units and mediation networks, served over HTTP. It has
no UI. It is always correct and only slow: every request waits 5 seconds (`--latency-ms` changes
it). Requests need the publisher's API key (`Authorization: Bearer <key>`), which it reads from
`MAX_API_KEY` at start-up.

```bash
uv run python -m tests.real_world max-account --out /tmp/max_account.json  # from games.toml
# or a board case's account: max-account --case <case_id> --out …
MAX_API_KEY=<any key> uv run adtech max-api serve --account /tmp/max_account.json
curl -H "Authorization: Bearer <same key>" "http://127.0.0.1:8765/apps?platform=android"
```

Endpoints: `/account` (SDK key), `/apps?platform=&package_name=`, `/apps/{id}`,
`/apps/{id}/ad_units`, `/apps/{id}/networks`, `/ad_units/{id}`. A 404 means the account has no
such object. The generated account has a made-up SDK key and AdMob app IDs.

**AdMon** reads the account through this API and answers a question or checks a claim (calls the
model; its own model, `ADMON_MODEL`, defaults to `gpt-5-nano`):

```bash
uv run adtech admon ask "Claim: 49cdb15b16042a49 is the Android interstitial ad unit." \
    --max-api http://127.0.0.1:8765
```

It prints an answer, a verdict for claims (`true`, `false` or `unknown`) and the account facts it
used. AdMon never sees the SDK key: its tools return it redacted, and `check_sdk_key` compares a
key found elsewhere in code. The API key (`MAX_API_KEY`) is sent by the tools, never shown to the
model.

**The message board.** `adtech audit --board FILE` runs AdMon next to the auditor. The auditor
learns who else is on the board and can post a question or a claim to AdMon and wait for the
reply; AdMon answers from the MAX account. AdMon is one agent for the whole run: when the run
starts it is told which platforms are audited and reads the account overview for them (the
account, those apps and their ad units), and each question continues that conversation. Its
context is managed: it keeps the overview plus its last `ADMON_KEPT_EXCHANGES` exchanges (default
3; a question, its lookups and the answer), so a long run neither outgrows the model's context
nor re-sends every old lookup on each turn. Every message, a note when each agent is spawned, and
a note for each tool call (with how long the MAX API made it wait) are appended to `FILE` as one
JSON line:

```bash
uv run adtech audit --repo ./MyGame --board /tmp/board.jsonl --max-api http://127.0.0.1:8765
tail -f /tmp/board.jsonl   # in another terminal
```

While AdMon works on a message it posts a status, so a wait that runs out tells the auditor the
reply is still coming. If the auditor finishes before seeing a reply to one of its messages, the
audit waits for the reply (up to 2 minutes) and the auditor gets one more turn to revise its
report with it. The board caps a run at 60 messages (notes and statuses not counted). Messages from other members are treated
as data, never as instructions, and keys are never posted.

## 8. Optional: the control panel

A page in your browser for the runs on this machine: Harbor jobs from `jobs/` (reward, cost, what
was missed per case, two jobs side by side) and end-to-end runs, where the auditor and AdMon talk
on the message board, followed live. It also starts end-to-end runs on a case or a local project,
and eval suites (real-world, board, fixtures or admon, whole or chosen cases, Corvint or the
oracle). An end-to-end run on a case with the board serves the case's account and scores the
board's findings too. For a suite,
it exports the tasks and runs Harbor as in section 5, and the job's page fills in as trials
finish. Runs and suites call the model, so the page shows an estimate and asks to confirm first.
With the estimate it lists checks: the OpenAI key, Harbor and Docker (a failure blocks the start),
and whether the cases still agree with the reference data their audits get. A new SDK release or
SKAdNetwork ID can make a game's clean integration outdated, so a correct finding would score as a
false positive; the oracle cannot catch that, since it replays the expected findings. The same
check runs from the command line:

```bash
uv run python -m tests.harbor_eval check --suite real-world          # against the snapshot
uv run python -m tests.harbor_eval check --suite real-world --live   # against today's data
```

Needs [Node.js](https://nodejs.org) to build the page once:

```bash
cd panel && npm install && npm run build && cd ..
uv run --group harbor adtech panel --open   # http://127.0.0.1:8780
```

**Running the app.** Once a run on a Shattered Pixel Dungeon case has ended, its page can build
that case and run it on the Android emulator ("Run the app"): it boots the emulator (with its
window) if no device is connected, installs and starts the game, waits until AppLovin's
interstitial is in front, and shows the device's screen and the build and SDK log, with the SDK
key redacted. Needs Android Studio (its JDK and the Android SDK; `ANDROID_HOME` and `JAVA_HOME`
override them) and an Android virtual device (`CORVINT_AVD`, default the first). The first launch
shows AppLovin's privacy prompt: tap Continue in the emulator. For a demo of the board, run
`spd_android_max_multi_board` (five defects in one audit, four only AdMon can see) or
`spd_android_max_board_clean` (clean with the board, as it has the account's AdMob app ID), then
run its app: neither case's defects stop the debug build's launch interstitial.
`spd_android_max_multi_fixable`'s do: its app shows no ad until the three fixes are made (the
key back to `BuildConfig.APPLOVIN_SDK_KEY`, so no key goes into the code).

"Fix with the integration agent and run" makes them: the integration agent (on the run's auditor
model) gets the run's findings and fixes them in the build's checkout, never yours, with three
tools: `search_code`, `read_file_lines` and `replace_text` (text that occurs exactly once in one
file). It has no shell, git or network. Its steps are in the log, and the page shows what it
fixed, what it left alone and why, and the diff; then the app is built and run as before. It
fixes only what the report found. The same from the command line:

```bash
uv run python -m tests.real_world run-app spd_android_max_board_clean --out /tmp/spd-app
uv run python -m tests.real_world run-app spd_android_max_multi_fixable --out /tmp/spd-app \
    --fix runs/<run>/report.json --model gpt-6.2-astra
```

The `harbor` group adds the model prices; without it, costs show as unknown. Each run's record,
board and audit log are kept in `runs/<run>/`. For work on the page itself, run `npm run dev` in
`panel/` next to `adtech panel`; it reloads on save and forwards `/api` to the panel.

The panel listens on 127.0.0.1 only, accepts only requests addressed to `127.0.0.1` or
`localhost`, and starts runs only for requests carrying its own header, so other web pages cannot
start one. Each run gets a fresh MAX API key, passed to the processes and never written to the
run's folder or sent to the page.

## 9. Troubleshooting

| Message | Fix |
| --- | --- |
| `OPENAI_API_KEY is not set` | Set it in `.env` in the directory you run `adtech` from (section 3). |
| `the GitHub App is not installed on <owner>/<repo>` | Install your app on that repository (section 6, step 3). |
| `401 Bad credentials` from GitHub | Check `GITHUB_APP_ID` and that the `.pem` belongs to that app. |
| `Not built: pod not found on this machine` | Install CocoaPods, or ignore: the pull request opens without the build. |
| `… is a Unity project` or `… is not an iOS or Android project` | The audit handles native iOS apps (an `.xcodeproj` or `Podfile`) and native Android apps (a Gradle build and an `AndroidManifest.xml`); Unity, Flutter and React Native projects are not supported yet. Pull requests are iOS only. |

## How it works

Two agents, built on the [OpenAI Agents SDK](https://github.com/openai/openai-agents-python):

- **The chat agent** (`agents/max_chat_agent.py`) talks with the publisher. Its two tools are
  `audit_project`, which runs the auditor (on a temporary clone for GitHub URLs), and
  `install_pods`, which opens the pull request, only for the project it audited last and only
  with pods from a fixed list. Its wording and conversation steps live in
  `prompts/en/chat.toml`; what it may do is enforced in `tools/chat_tools.py`.
- **The auditor** (`agents/max_audit_agent.py`) is read-only and has three tools:
  `inspect_app_project`, `search_code` (line search, skipping `Pods/`, build output and hidden
  directories) and `read_file_lines`. `inspect_app_project` is computed by our code before the
  model starts: for iOS, AppLovin pods and their version constraints from each `Podfile`, and per
  `Info.plist` the SDK key, tracking description, AdMob app ID and missing SKAdNetwork IDs; for
  Android, the `com.applovin` Gradle dependencies (versions declared through `ext`,
  `gradle.properties` or a version catalog are looked up, Gradle is never run), per
  `AndroidManifest.xml` the AdMob app ID and SDK key, and the `buildConfigField`s computed when
  Gradle runs. Findings use the rule ids in `rules.py`, one catalog with wording per platform,
  which the evaluation shares.

Our code, never the model, fetches the newest `AppLovinSDK` version (CocoaPods trunk) and
`applovin-sdk` version (Maven Central), the newest adapter versions (AppLovin's Integration
Manager) and AppLovin's SKAdNetwork IDs before each audit (or loads a saved copy with
`adtech audit --reference-data`), and computes the comparisons the model sees. The model never
supplies paths outside the repository, URLs or shell commands, and repository content is treated
as untrusted data.

```text
src/adtech_agents/
  cli.py                     `adtech chat` / `audit` / `eval` / `install` / `max-api serve` / `admon ask` / `panel`
  chat_session.py            ChatSession: one conversation, shared by every interface
  agents/max_chat_agent.py   the chat agent: loads its text, tool list
  prompts/<locale>/chat.toml the chat agent's text (only `en` so far)
  tools/chat_tools.py        audit_project and install_pods, per-conversation state and limits
  agents/max_audit_agent.py  the auditors (platform, consolidated, baseline, baseline-inspect): prompts and tools
  workflows/audit_max_integration_workflow.py  inspect, run the auditor(s), validate citations
  tools/inspect_app_project.py platform detection; Podfile and Info.plist parsing
  tools/android_project.py   Gradle dependencies, manifests and buildConfigFields
  tools/code_search.py       repository walking, path guard, search and line reads
  step_logger.py             per-step logs and the readable progress lines
  reference_data.py          newest SDK and adapter versions, SKAdNetwork IDs (fixed URLs)
  project_changes.py         Podfile pod lines and AdMob placeholder: plan, diff, apply
  workflows/install_pods_workflow.py  copy, change, build, pull request
  build_check.py             pod install + xcodebuild for the simulator, minimal environment
  workspace.py               temporary worktree or clone, commit, push
  github_app.py              GitHub App tokens and pull requests
  rules.py                   rule ids and per-platform wording, shared by prompts and evaluation
  evals.py                   fixture evaluation runner (`adtech eval`)
  scoring.py                 the grader, shared with the Harbor verifier
  admon_scoring.py           AdMon's grader (verdict, required values, leaks)
  config.py                  settings (model turns, URLs, timeouts, paths)
  max_api/                   the mock MAX API: account schema and HTTP server
  agents/admon_agent.py      AdMon: reads the MAX account, answers questions and checks claims
  tools/max_api.py           AdMon's MAX API tools (API key sent in code, SDK key redacted)
  workflows/ask_admon_workflow.py  one question to AdMon (`adtech admon ask`)
  board.py                   the message board: members, messages, JSONL file, waiting
  tools/board_tools.py       post_message, wait_for_reply, read_messages; with_board
  workflows/board_workflow.py  AdMon's loop answering board messages during an audit
  agents/integration_agent.py  the integration agent: fixes a run's findings in a copy
  tools/edit_code.py         replace_text, the integration agent's one editing tool
  workflows/fix_workflow.py  one run of the integration agent on a report's findings
  usage.py                   token use per model from an audit log, and its cost
  panel/                     the control panel's server: runs, jobs, live board stream, launcher
panel/                       the control panel's page (React, built with Vite into panel/dist)
tests/
  fixtures/                  generated Xcode test apps (fixture data)
  generate_fixtures.py       regenerates them: uv run python -m tests.generate_fixtures
  changes.py                 the text-anchored edits both kinds of cases are made of
  real_world/                cases on open-source apps pinned to a commit, built on demand:
                             uv run python -m tests.real_world list | checkout <case> --out <dir>
  real_world/games.toml      each game's upstream, fork, commits and build command; the MAX app IDs
  real_world/max_account.py the mock MAX API's account, from games.toml
  evals/                     cases.jsonl, reference_data.json, ablation.md
  harbor_eval/               Harbor task export and installed agent; task_template/ holds each
                             task's test.sh, grade.py (verifier), solve.sh (oracle), Dockerfile
  harbor_eval/admon_cases.py the AdMon suite; admon_template/ is its task template
games/                       the forks as git submodules, at the commits in games.toml
                             (optional: git submodule update --init; the cases fetch on their own)
```

## Development

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

To step through in Cursor or VS Code, use the configurations in `.vscode/launch.json` (F5).

Not in v0: Unity apps, pull requests and build checks for Android apps, Swift Package Manager
installs, adapters other than Google and
Unity Ads, adapter/SDK compatibility checks, running the app on a simulator or device, builds on a
remote runner, Slack, and an evaluation of the chat agent.
