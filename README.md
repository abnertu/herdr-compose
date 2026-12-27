# herdr-compose

Run separate development services for each Git worktree, so that parallel coding agents do not collide.

[![Validate](https://github.com/abnertu/herdr-compose/actions/workflows/validate.yml/badge.svg)](https://github.com/abnertu/herdr-compose/actions/workflows/validate.yml)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

## What it does

- `pcw` gives each worktree its own [Process Compose](https://github.com/F1bonacc1/process-compose) instance and a block of 10 ports.
- The current directory selects the instance, so you and your agents use the same commands in each worktree.
- `pcw up` returns when all services are ready. If a service fails, it names the service and the reason.
- A [Herdr](https://herdr.dev/) plugin can start the services when Herdr creates a worktree. On Linux, it stops them when Herdr removes the worktree.

## Install

Requirements:

- Linux or Windows.
- [Python](https://www.python.org/) 3.12 or later.
- [Process Compose](https://f1bonacc1.github.io/process-compose/installation/). The tests use 1.124.0.
- Optional: [Herdr](https://herdr.dev/tui/docs/install/) 0.9 or later, for the plugin. The tests use 0.9.5.
- Optional: [Neovim](https://neovim.io/), for the development tab of the plugin.

On Linux, clone the repo, and put `pcw` on your `PATH`:

```bash
git clone https://github.com/abnertu/herdr-compose.git
cd herdr-compose
mkdir -p ~/.local/bin
ln -s "$PWD/pcw" ~/.local/bin/pcw
```

On Windows, clone the repo in PowerShell. Then put a `pcw.cmd` in a directory on your `PATH`:

```powershell
git clone https://github.com/abnertu/herdr-compose.git
cd herdr-compose
$bin = "$HOME\.local\bin"
New-Item -ItemType Directory -Force $bin
Set-Content "$bin\pcw.cmd" "@python `"$PWD\pcw`" %*"
$env:Path += ";$bin"
```

The last line is only for the current terminal. Add the directory to your user `PATH` in the Windows settings.

To use the plugin, link the checkout:

```bash
herdr plugin link "$PWD"
```

## Usage

1. Add a `process-compose.yaml` to the root of your project. Use the ports `PCW_PORT_0` to `PCW_PORT_9`:

   ```yaml
   version: "0.5"

   processes:
     web:
       command: "python3 -m http.server ${PCW_PORT_0} --bind 127.0.0.1"
       readiness_probe:
         http_get:
           host: 127.0.0.1
           port: "${PCW_PORT_0}"
           path: /
         period_seconds: 1
         failure_threshold: 30
   ```

2. Commit the file, so that each new worktree contains it.
3. Start the services in a worktree:

   ```bash
   pcw up
   ```

   The command prints the ports of the worktree:

   ```text
   PCW_PORT_0=21000
   PCW_PORT_1=21001
   ...
   ```

4. Run a command that needs the ports:

   ```bash
   pcw run -- sh -c 'curl "http://127.0.0.1:$PCW_PORT_0/"'
   ```

   In PowerShell:

   ```powershell
   pcw run -- powershell -c 'curl.exe "http://127.0.0.1:$env:PCW_PORT_0/"'
   ```

On Windows, the command of the example is `python` in place of `python3`.

Each long-running service needs a readiness probe. Without one, `pcw up` fails after its timeout. A process that ends with exit status 0 needs no probe.
Process Compose stops a service after `failure_threshold` failed probes. The default is 3, so allow for a slow start.

### Commands

| Command | Result |
| --- | --- |
| `pcw up [--timeout S]` | Start the services if necessary, and wait until they are ready. The default timeout is 120 seconds. |
| `pcw down [--worktree PATH]` | Stop the services and release the ports. |
| `pcw run -- CMD` | Run a command with the ports in its environment. |
| `pcw pc ARGS` | Run a Process Compose client command, such as `process list`, `process logs web` or `attach`. |
| `pcw prune` | Stop the services of worktrees that no longer exist. |

### Coding agents

Add this section to the `AGENTS.md` of your project:

```markdown
## Development services

`pcw` controls the services of this worktree only. Do not start a service directly.

- Start all services and wait until they are ready: `pcw up`. It prints the ports.
- Show the state: `pcw pc process list -o wide`.
- Read a log: `pcw pc process logs NAME --tail 100`.
- Restart a service: `pcw pc process restart NAME`. Then run `pcw up` to wait until it is ready.
- Run a command that needs the ports, such as a test: `pcw run -- CMD`.
```

### Herdr plugin

On Linux, `herdr worktree remove` stops the services of the worktree. This needs no setting.

To also start the services when Herdr creates a worktree, set this option in your project:

```bash
git config pcw.autostart true
```

Autostart runs the code of the new worktree. Set it only in a repo whose branches you trust.

The `dev` action opens a tab with Neovim and the Process Compose TUI for the active workspace. On Windows, its name is `dev-windows`:

```bash
herdr plugin action invoke dev --plugin herdr-compose
```

### Ignored files

Git does not copy ignored files, such as `.env`, to a new worktree. On Linux, a Git hook in your project can copy them from the main worktree:

1. Show the path of the hook, and open that file in an editor:

   ```bash
   git rev-parse --git-path hooks/post-checkout
   ```

2. Add this script. If the file has content, add only the lines after the first. List your files after `in`:

   ```sh
   #!/bin/sh
   # Copy ignored files to a new worktree. Only there, the old commit is all zeros.
   case $1 in
     *[!0]*) ;;
     *)
       main=$(git rev-parse --path-format=absolute --git-common-dir)/..
       for file in .env; do
         if [ -f "$main/$file" ] && [ ! -e "$file" ]; then
           cp -p "$main/$file" "$file"
         fi
       done
       ;;
   esac
   ```

3. Make the hook executable:

   ```bash
   chmod +x "$(git rev-parse --git-path hooks/post-checkout)"
   ```

Git runs the hook before `git worktree add` ends, so the files are there before `pcw up` or autostart starts the services.
The code of the new worktree can read the copied files. Use the hook only in a repo whose branches you trust.

The hook does not cover these cases:

- A worktree that already exists. Copy the files by hand.
- A later change of a file in the main worktree. The hook makes a copy, not a link.
- A repo that sets `core.hooksPath`. Git can track that directory, or other repos can share it.
- Windows. The hook is not tested there.

### Windows

Windows does not delete a directory that a running service uses. Stop the services before you remove a worktree:

```powershell
pcw down
```

If you forget this, the removal fails, but Git no longer knows the worktree. Run `pcw prune`, and then delete the empty directory.

The plugin needs PowerShell as the shell of new panes, which is the Herdr default.

The API of each instance listens on `127.0.0.1`, on a port from 27000 to 27599. It needs a token that only `pcw` supplies.

## Who does what

| Task | Owner |
| --- | --- |
| Create and remove worktrees, tabs and panes | Herdr |
| Start, probe, restart and log the services | Process Compose |
| Select the instance and allocate its ports | `pcw` |
| Install dependencies and supply ignored files, such as `.env` | Your project |
| Separate shared state, such as a database | Your project |

## Limits

- Services do not start again after a reboot, or when you open an existing worktree. Run `pcw up`.
- Process Compose prefers the values of a `.env` file. Do not define `PCW_*` there.
- `pcw` does not copy ignored files to a new worktree. A [Git hook](#ignored-files) in your project can do this.
- `pcw` reads only `process-compose.yaml` or `process-compose.yml`, and the related override file. It ignores `compose.yaml`.

## License

Copyright (C) 2026 abner.

herdr-compose is free software under the GNU General Public License, version 3 or (at your option) any later version (GPL-3.0-or-later). See [LICENSE](LICENSE).
