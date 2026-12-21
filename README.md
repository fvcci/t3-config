# T3 Code config

Install the Dracula theme, custom icons for Dot and Devin Cloud, and a local provider that lets you talk to your ChatGPT Dot from T3 Code.

**Installing replaces your model favourites** with the seven entries below. It also replaces the [Dracula theme](dracula.json) and [Dot icon](dracula.webp) and sets `defaultTheme` to `dracula`. Credentials and unrelated T3 settings stay local.

## Install

Run these commands on the machine that runs T3 Code. Use macOS, Linux, or WSL with T3 running inside WSL. The Dot provider needs a Unix terminal and cannot run in native Windows.

1. Install Git, Python 3.10 or newer, [uv](https://docs.astral.sh/uv/), and the Codex CLI. Put `codex` and `uv` on your `PATH`.
2. Sign in to Codex with ChatGPT. Run `codex --enable tui_dots`, open `/dot`, and check the conversation title. Exit Codex.
3. Clone this repo or your own fork.

```sh
git clone https://github.com/fvcci/t3-config.git
cd t3-config
python3 install.py --dry-run
```

In [config.json](config.json), set `providerInstances.acpRegistry_felix_dot.displayName` to the exact title you saw in Codex. The default is **Felix’s Dot**. Review the favourites, then run `python3 install.py`.

The [installer](install.py) uses `T3CODE_HOME`, which defaults to `~/.t3`. It registers Devin and looks for the optional `devin` executable in your existing Devin Cloud settings, on your `PATH`, or in T3's tools. If it can't find one, it leaves Devin Cloud unchanged.

## Favourites

| Order | Provider | Model ID |
| --- | --- | --- |
| 1 | Claude | `claude-fable-5-2` |
| 2 | Codex | `gpt-daybreak-blue-latest` |
| 3 | Devin | `gemini-4-neon-high` |
| 4 | Devin | `claude-fable-5-2-medium` |
| 5 | Devin Cloud | `default` |
| 6 | Felix’s Dot | `felix-dot` |
| 7 | Codex | `gpt-6.3-astra` |

T3 can only show models available through your providers.

## Sync or undo

Sync runs one way, from Git to T3. The next sync overwrites stars you changed in T3. Keep the checkout clean for sync. To keep your own choices, edit [config.json](config.json) in your fork, then commit and push the changes.

- Run `python3 install.py --sync` on each machine from a clean checkout you trust. It pulls with Git's fast-forward-only option and runs the updated installer.
- Run `python3 install.py --restore` to undo the most recent install that changed files. Restore refuses to overwrite later edits and leaves the Python virtual environment in place. The private backup in `$T3CODE_HOME/t3-config-backup.json` can contain your old settings. Keep it out of Git.

Keep `$T3CODE_HOME/t3-config-backup.json` private. It can contain your full previous T3 settings.

## How Dot works

The [Dot provider](dot-acp) runs Codex locally and uses `pyte` in `~/.local/share/t3-dot/.venv` to read the terminal. A custom `T3CODE_HOME` gets its own provider and environment under `$T3CODE_HOME/t3-dot`. The provider checks the Dot title and draft before sending text. Installation sends no test message.

**Every T3 thread using this provider shares the same Dot conversation.** Attachments are unsupported. If you see a reply timeout, check Dot before resending.

Codex's experimental `/dot` screen can change and break message verification. T3 interface changes can also break the icon CSS. Run the [offline installer tests](test_install.py) with `python3 -B -m unittest -v`.
