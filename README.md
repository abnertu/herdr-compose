# herdr-compose

Run separate development services for each Git worktree, so that parallel coding agents do not collide.

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

## What it does

- `pcw` gives each worktree its own [Process Compose](https://github.com/F1bonacc1/process-compose) instance and a block of 10 ports.
- The current directory selects the instance, so you and your agents use the same commands in each worktree.
- `pcw up` returns when all services are ready. If a service fails, it names the service and the reason.
- A [Herdr](https://herdr.dev/) plugin can start the services when Herdr creates a worktree. It stops them when Herdr removes the worktree.

## Install

Requirements:

- Linux.
- [Python](https://www.python.org/) 3.12 or later.
- [Process Compose](https://f1bonacc1.github.io/process-compose/installation/). The tests use 1.124.0.
- Optional: [Herdr](https://herdr.dev/tui/docs/install/) 0.9 or later, for the plugin. The tests use 0.9.5.
- Optional: [Neovim](https://neovim.io/), for the `dev` action of the plugin.

Clone the repo, and put `pcw` on your `PATH`:

```bash
git clone https://github.com/abnertu/herdr-compose.git
cd herdr-compose
mkdir -p ~/.local/bin
ln -s "$PWD/pcw" ~/.local/bin/pcw
```

To use the plugin, start Herdr and link the checkout:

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

Each long-running service needs a readiness probe. Without one, `pcw up` fails after its timeout. A process that ends with exit status 0 needs no probe.

### Commands

| Command | Result |
| --- | --- |
| `pcw up [--timeout S]` | Start the services if necessary, and wait until they are ready. The default timeout is 120 seconds. |
| `pcw down [--worktree PATH]` | Stop the services and release the ports. |
| `pcw run -- CMD` | Run a command with the ports in its environment. |
| `pcw pc ARGS` | Run a Process Compose client command, such as `process list`, `process logs web` or `attach`. |
| `pcw prune` | Stop the services of worktrees that were removed without Herdr. |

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

`herdr worktree remove` stops the services of the worktree. This needs no setting.

To also start the services when Herdr creates a worktree, set this option in your project:

```bash
git config pcw.autostart true
```

Autostart runs the code of the new worktree. Set it only in a repo whose branches you trust.

The `dev` action opens a tab with Neovim and the Process Compose TUI for the active workspace:

```bash
herdr plugin action invoke dev --plugin herdr-compose
```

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
- `pcw` reads only `process-compose.yaml` or `process-compose.yml`, and the related override file. It ignores `compose.yaml`.

## License

Copyright (C) 2026 abner.

herdr-compose is free software under the GNU General Public License, version 3 or (at your option) any later version (GPL-3.0-or-later). See [LICENSE](LICENSE).
