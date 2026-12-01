# Plex Code

Plex Code is an open-source terminal coding agent in the style of the early 2025 Claude Code research preview. It reads and edits the project in the current directory, runs shell commands, and uses git — and it asks before it writes, runs a command, or commits.

It is powered by [Perplexity Sonar](https://docs.perplexity.ai/). You bring your own API key. Plex Code is not affiliated with Perplexity or Anthropic, and it does not use Perplexity's logo.

The feature set is intentionally the one coding CLIs had around March 2025: one session, workspace tools, permission prompts, project memory, and slash commands. It does not include subagents, hooks, plugin marketplaces, MCP, or background cloud runs.

## Install

Python 3.9 or newer. From a checkout:

```bash
pip install .
```

Or, isolated from the rest of your Python:

```bash
pipx install .
```

If `plex` is not on your `PATH`, the same program is `python -m plexcode`.

### macOS and Linux

```bash
python3 -m pip install .
plex --mock
```

```bash
python3 -m pip install --user pipx
pipx install .
```

### Windows PowerShell

```powershell
py -m pip install .
plex --mock
```

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
pipx install .
```

### Windows cmd

```bat
py -m pip install .
plex --mock
```

## API key

The key is read in this order:

1. `PPLX_API_KEY`
2. `PERPLEXITY_API_KEY`
3. The `api_key` field in the config file

Nothing in the repository stores a key. A terminal session with no key set will ask once and save it. Input is hidden. `/config key` changes it later.

```bash
export PPLX_API_KEY="pplx-..."          # bash / zsh
```

```powershell
$env:PPLX_API_KEY = "pplx-..."          # PowerShell
```

```bat
set PPLX_API_KEY=pplx-...               # cmd
```

`PERPLEXITY_API_KEY` is accepted the same way. An environment variable overrides the file until you unset it and start again.

Config file location:

| System | Path |
| --- | --- |
| Windows | `%APPDATA%\plexcode\config.json` |
| macOS | `~/Library/Application Support/plexcode/config.json` |
| Linux | `$XDG_CONFIG_HOME/plexcode/config.json` or `~/.config/plexcode/config.json` |

`PLEX_CONFIG_DIR` overrides that directory. On macOS and Linux the file is written with mode `0600`.

## Usage

```bash
plex                  # interactive session in the current directory
plex -w ~/project     # another workspace
plex --model sonar    # sonar, sonar-pro, sonar-reasoning, sonar-reasoning-pro
plex -p "read README.md"
plex --mock           # offline, no key, no network
```

`PLEX_MOCK=1` is the same as `--mock`. `PLEX_MODEL` overrides the saved model when you do not pass `--model`.

In the session, type normally. A line that ends with `\` continues on the next line. The reply streams as Markdown. Ctrl-C during a reply cancels it. Ctrl-C on the prompt asks you to press it again to quit. Ctrl-D quits.

One-shot mode prints the answer and exits:

```bash
plex -p "list the files and tell me what this repo is"
```

Piped input is a batch of lines (welcome banner included). Permission prompts are not possible on a pipe, so writes, shell, and commits are denied unless you pass `--yes`:

```bash
printf '%s\n' "list files" "/exit" | plex --mock
plex --yes -p "write notes.txt: hello"
```

`--yes` approves every write, shell command, and git commit for that process. Use it for a command you have already reviewed.

## What the agent can do

Sonar's early chat API did not take a tools array, so the model requests tools with a small JSON block in its reply. Plex Code parses those blocks, runs the tool, and sends the result back. It stops at a final answer or after a step limit (default 15, `/config max-steps` or `--max-steps`).

| Tool | Permission | What it does |
| --- | --- | --- |
| `read_file` | allowed | Read a UTF-8 file, with line numbers |
| `list_dir` | allowed | List one directory |
| `glob` | allowed | Find files by glob |
| `grep` | allowed | Regex search |
| `git_status`, `git_diff`, `git_log` | allowed | Read git state inside the workspace |
| `write_file`, `edit_file` | prompt | Create, overwrite, or patch a file. A diff is shown first |
| `bash` | prompt | Run a command in the workspace |
| `git_commit` | prompt every time | Stage the paths you name and commit |

Reads stay inside the workspace. `..`, absolute paths outside the root, and symlinks that point outside are rejected. `list_dir`, `glob`, and `grep` skip `.git`, `node_modules`, virtualenvs, and build directories. Existing CRLF files stay CRLF. New files use LF.

The shell is PowerShell on Windows and the user's shell (`bash`, `zsh`, `fish`, or `sh`) on macOS and Linux. `PPLX_API_KEY` and `PERPLEXITY_API_KEY` are removed from the command's environment. A timeout (default 30s, max 120s) stops the process and the children it started.

Permission answers:

- `y` / `yes` — allow this one
- `n` / `no` — deny it (empty input denies)
- `a` / `always` — allow that kind of action until you quit

"Always" is not saved to disk. Git commit does not stick: each commit shows the message and status and asks again, unless the process was started with `--yes`.

## Slash commands

| Command | |
| --- | --- |
| `/help` | List commands |
| `/clear` | Forget the conversation. Token totals stay |
| `/compact` | Summarize the conversation and continue from the summary |
| `/config` | Show the config path, masked key, model, and step limit |
| `/config key` | Save a new API key |
| `/config model NAME` | Save the model |
| `/config max-steps N` | Save the step limit (1–50) |
| `/model` / `/model NAME` | List or save a model |
| `/init` | Draft `PLEX.md` from the repo and ask before writing it |
| `/memory` | Show the memory loaded into the system prompt |
| `/cost` | Token totals and an estimated price |
| `/exit` | Quit (`/quit`, `exit`, and `quit` too) |

`PLEX.md` (or `plex.md`) in the workspace root is re-read on every turn and added to the system prompt. `/init` builds it from the README, the top-level layout, and common test commands. With a live key, the model may revise that draft before the write prompt. In mock mode the draft is local only.

`/cost` uses token counts from the API when Sonar sends them. Otherwise the count is estimated from message length and labeled as such. Dollar figures use approximate early-2025 list prices per million tokens and skip per-request search fees. They are not a bill.

Models: `sonar`, `sonar-pro` (default), `sonar-reasoning`, `sonar-reasoning-pro`.

## Mock mode

`--mock` is a deterministic offline model so you can try the session, and so tests can run, without a key. It handles one tool hop for short requests:

```text
list files
read README.md
grep TODO
glob *.py
replace "old" with "new" in app.py
write notes.txt: hello
run python -c "print(1)"
git status
commit with message "msg" notes.txt
```

Anything else gets a short reply that explains the mock is active. The real Sonar model is the one that handles open-ended work.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests do not call the network. The Sonar client is exercised with a fake HTTP transport. Git tests use a temporary repository and skip themselves if `git` is not installed.

GitHub Actions runs the suite on Ubuntu, macOS, and Windows, on Python 3.9 and 3.12. Ubuntu 3.9 uses `ubuntu-24.04`, because current `ubuntu-latest` no longer publishes that interpreter. macOS uses `macos-15-intel`: `macos-latest` is the arm64 pool, and a job that never acquires one of those runners is cancelled after about 15 minutes. Pull requests run the workflow once. Pushes run it only on `main`, so a commit on an open pull request does not also start a second `push` run.

## Scope

Included, matching a March 2025 coding CLI:

- Streaming multi-turn session, with Ctrl-C to cancel the current reply
- Workspace read, search, edit, shell, and git
- Permission prompts
- `PLEX.md` project memory
- The slash commands above
- Bring-your-own-key Sonar chat completions

Not included, because they showed up later or are a different product: subagents, hooks, plugins, MCP, background or cloud runs, and newer model APIs.

## License

[MIT](LICENSE)
