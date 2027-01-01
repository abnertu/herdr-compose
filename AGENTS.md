# AGENTS Instructions

herdr-compose gives each Git worktree its own Process Compose instance and its own ports, through the command `pcw` and a Herdr plugin. Developers and their coding agents run it on their own machines.

## Scope

- Build only the parts that the user named. A part is a command, an option, a package, a tool or a guide.
- Write each part that a review finding or your own idea asks for as a question to the user. Do not build it. A project otherwise grows beyond its purpose.

## Ownership

| Task | Owner |
| --- | --- |
| Worktrees, tabs and panes | Herdr |
| Start, probes, restart and logs of services | Process Compose |
| Instance selection, port allocation and cleanup of leftover services | `pcw` |
| Dependencies, ignored files such as `.env`, and shared state such as a database | The project that uses `pcw` |

## Architecture

- Use only the Python 3 standard library. A symlink to `pcw` installs it, with no build step.
- Keep the code that depends on the operating system in `pcwlib`. `linux.py` and `windows.py` offer the same functions.
- Keep all other worktree logic in `pcw`. Put only commands in `herdr-plugin.toml`.
- Select the instance from the current directory alone. Do not add an option or environment variable that selects it for `up`, `run` or `pc`.
- Support Linux and Windows. Do not add code for other platforms.
- Make the API private to the user: a Unix socket in a private directory on Linux, and a loopback port with a token on Windows.
- Run project code automatically only after the user opts in through the local Git config. Never read such a setting from a tracked file: a branch could then turn it on.

## Git

- Write commits in [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) format.
- Start the type, the scope and the description in lowercase. Keep the case of code identifiers and proper nouns.
- For a non-trivial change, write a commit body that explains why.
- Mark a breaking change with `!` and a `BREAKING CHANGE:` footer.
- Author commits as the user alone. Add no agent trailers or links, such as `Co-Authored-By` or a session URL.
- Commit as the plan progresses.
- Before you push, squash related commits into one commit to keep the history clean.
- Push only after the user approves that push. A push is public and starts pipelines.

## Tests

- Add a test to the repo only when it guards behavior that no existing test covers.
- The test must fail when that behavior breaks. Weigh this before you add each test. A test that cannot fail hides the break that it claims to guard.
- Run throwaway tests freely to check your work.
- Keep throwaway tests out of the repo unless they meet the bar above.
- Test through the commands `pcw` and `herdr`. Do not import `pcw` or read its state files: the record format is not a contract.
- Derive each test case from `IsolatedCase`, which gives it its own `HOME` and `XDG_*` directories. Keep these directories directly below `/tmp`: a Unix socket path has a limit of 107 bytes.
- Run only one test process at a time on one host: all tests share one port range. For a parallel run, give each run its own network and PID namespace.

## Validation

- Load the `code-quality` skill before you change code.
- Prove a result on the program that the user runs, in its version. A test with another copy can pass while the program of the user fails.
- For each change, run `scripts/check-files.sh`. It checks the format, the lint findings and the types of each language, and the generated reference. CI runs it too.
- Run `scripts/check-files.sh --fix` to format the files and to apply the safe lint fixes.
- Take the development tools from the nixpkgs revision in the header of that script. `pcw` and its users need neither Nix nor these tools.
- When you add a file in a new language, add its formatter and its linter to `scripts/check-files.sh`.
- Keep `pcw`, `pcwlib` and `scripts` under pyright strict. Start each test file with `# pyright: standard`.
- Run `python3 scripts/generate-reference.py` after you change a command, an option or a help text of `pcw`. `scripts/check-files.sh` fails while `docs/reference/cli.md` is stale.
- For a code change, run `python3 -m unittest`. It needs `herdr`, `process-compose` and `nvim` on `PATH`.
- Also wait for the Windows job of `Validate` on a branch, because a Linux host cannot run `pcwlib/windows.py`.
- For a docs change, run each changed command from a new clone, with a temporary `HOME`.

## CI

- Keep a CI check only when it catches a concrete failure that no existing check covers.
- Identify that failure before you add or keep the check.
- Apply the test rules to CI checks too.
- Run the repo's entry points against real inputs or isolated fixtures.
- Reject duplicate checks, source-text assertions, copied inventories and checks that only prove that a command or file exists. Such a check adds run time and catches no failure.
- Propagate command failures.
- Count a missing prerequisite or skipped required coverage as a failure. A skipped check otherwise reports success.
- After you change these rules, audit the repo against them.
- Validate changes locally. Then verify the required CI on the pushed commit. The CI environment differs from the local one.
- Set a time limit for each job, such as `timeout-minutes` or `timeout`. A hung job otherwise holds a runner until the host limit.
- Report each uncovered contract and each unavailable check.
- Name CI files in kebab-case by purpose, such as `deploy-production.yml`.
- Keep reserved host filenames, including `.gitlab-ci.yml`.
- Name workflows in Title Case, such as `Deploy Production`.
- Keep the repository name out of workflow names.
- Name the workflow that validates the whole repository by its action alone, such as `Validate`.
- Name job IDs in snake_case, such as `build_image`.
- Preserve proper nouns and code identifiers when applying case.
- Prefer a specific purpose, such as `deploy-production.yml`, over a vague name, such as `production.yml`.
- Omit redundant host or artifact words, as in `github-action-build.yml` and `build-workflow.yml`.
- Name each workflow, job and step by its target and action.
- Keep job display names unique within the repository. Required checks select a job by its name.
- Update dispatch references, dependencies, release gates, required check contexts and badges together when renaming CI artifacts.
- Run the checks in a workflow on `pull_request` and on `push` to branches.
- In a workflow with a `paths` filter, include each local action and each reusable workflow that the workflow uses. A change to one of them then starts the workflow.
- Start each GitHub step name with a verb, such as `Install Dependencies` or `Run Tests`.

## Docs

- Keep each doc concise and plain. Each sentence must carry information.
- Write only general rules in `AGENTS.md`. A general rule changes how an agent does later, unrelated tasks.
- Record a fact about one place or one failure at its source: a code comment, a test, a commit body, an ADR or an issue.
- Generate a reference for options, commands and an API from the code. Write Markdown by hand only for content that no declaration holds. A hand-copied table goes stale.
- Give the reason of a rule in the same list item, when an agent cannot derive it. The reason decides the cases that the rule does not name.
- Start a section of rules with a lead paragraph only when its rules share one reason or one principle. State it in one to three descriptions.
- Write no instruction in a lead. Write each rule as a list item, one rule for each item.
- A lead must decide a case that no item names. Delete a lead for which you can name no such case.
- State only what a reader can check in the code, a test, a measurement or a source. Describe a planned feature as planned.
- Leave out praise words, such as `powerful` or `seamless`. Use `all`, `each` and `never` in a claim only when the code enforces it.
- Use the word that a developer with English as a second language knows. Explain a term of the project once, at its first use.
- Write English docs in US English. Follow these rules of [ASD-STE100](https://www.asd-ste100.org/), but not its dictionary:
  - Give one instruction in each sentence.
  - Write instructions in the imperative and in the active voice.
  - Use one word for one meaning, and one meaning for one word.
  - An instruction has 20 words or fewer. A description has 25 words or fewer.
- Review each sentence over these limits. Split it if it holds more than one instruction or fact.
- Use a numbered list for three or more instructions in a fixed order, also across sentences.
- Write a set of full-sentence items, or of more than five items, as a bullet list. Otherwise, the set can stay in one sentence, even when the sentence is over the limits.
- Write a non-English doc in two passes:
  1. Write an English draft to these rules.
  2. Translate the draft:
     1. Keep its sentence boundaries and one term for each concept.
     2. Keep commands, paths and code unchanged.
     3. Use the natural word order of the target language.
