# AGENTS Instructions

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
- Take the API endpoint from the record. Do not compute it again: `XDG_RUNTIME_DIR` can differ between callers of one instance.
- Herdr runs plugin commands in the plugin root. In `pcw herdr`, read the worktree path from the event or context JSON, not from the current directory.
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

- For a code change, run `python3 -m unittest`. It needs `herdr`, `process-compose` and `nvim` on `PATH`.
- Also wait for the Windows job of `Validate` on a branch, because a Linux host cannot run `pcwlib/windows.py`.
- For a docs change, run each changed command from a new clone, with a temporary `HOME`.

## Docs

- Keep each doc concise and plain. Each sentence must carry information.
- Write only standing rules in `AGENTS.md`. A standing rule changes how an agent does later, unrelated tasks.
- Record a fact about one place or one failure at its source: a code comment, a test, a commit body, an ADR or an issue.
- Give the reason of a rule in the same list item, when an agent cannot derive it. The reason decides the cases that the rule does not name.
- Write English docs in US English, to the [ASD-STE100](https://www.asd-ste100.org/) writing rules:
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
