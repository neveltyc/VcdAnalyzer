<p align="center">
  <h1 align="center">VCD Analyzer</h1>
  <p align="center">
    A fast, single-file CLI for inspecting Verilog <b>VCD</b> waveforms &mdash;
    built for RTL debug, agent workflows, and anyone who wants answers without opening a waveform viewer.
  </p>
</p>

<p align="center">
  <b>English</b> &nbsp;|&nbsp; <a href="README_zh.md">中文</a>
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-1.6.3-3366cc?style=flat-square">
  <img alt="Python" src="https://img.shields.io/badge/python-3.8+-3366cc?style=flat-square&logo=python&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-3366cc?style=flat-square">
</p>

---

## Why VCD Analyzer?

You have a giant `.vcd` dump from simulation and you need to know what happened to `state[3:0]`
between 17.3 us and 17.6 us. Opening GTKWave means waiting for the GUI, clicking through the
hierarchy, zooming in, squinting at values. This tool gives you the answer in one command.

It is also designed from the ground up for **agent-assisted workflows**: every command has a
`--json` mode that emits compact, machine-readable output so LLM agents can inspect waveforms
without a GUI.

For giant dumps (GB-scale) the full variant adds an **index sidecar**: a one-time
`index` build (~0.2% of the file) turns point queries that would scan the whole
file for minutes into sub-second lookups — built for you in the background while
you keep working.

```bash
python vcd_analyzer.py search sim.vcd --condition "state=5" --show data,valid --begin 17us
```

## Quick start

```bash
# What's in this file?
python vcd_analyzer.py info sim.vcd

# Show me the clock and reset
python vcd_analyzer.py list sim.vcd --filter clk,rst

# What happened between 100 ns and 200 ns?
python vcd_analyzer.py dump sim.vcd --begin 100ns --end 200ns --filter state

# When was valid=1 AND ready=1 at the same time?
python vcd_analyzer.py search sim.vcd --condition "valid=1,ready=1" --show data

# When did req transition while ready was low, or clk rise while valid was high?
python vcd_analyzer.py search sim.vcd --condition "changed(req),ready=0" --show state
python vcd_analyzer.py search sim.vcd --condition "rise(clk),valid=1" --show data

# When did ANY of several channels handshake? (repeat --condition to OR)
python vcd_analyzer.py search sim.vcd --condition "ch0_valid=1,ch0_ready=1" \
                                      --condition "ch1_valid=1,ch1_ready=1"

# Give me a snapshot at exactly 17.55 us
python vcd_analyzer.py snapshot sim.vcd --at 17.55us --filter state,init_done

# Any signal change count, static vs active?
python vcd_analyzer.py summary sim.vcd --filter dll_*

# Index a 10 GB dump once; every later query is instant (full variant)
python vcd_analyzer.py index sim.vcd
```

## Install: full or lite

Two single files, no dependencies, Python 3.8+.

| | **full** — `vcd_analyzer.py` (default) | **lite** — `vcd_analyzer_lite.py` |
|:--|:--|:--|
| Seven query commands, output and semantics | identical | identical |
| Index sidecar acceleration for huge dumps | ✅ built and used automatically | ❌ `index` answers with a pointer to the full file |
| Native multi-core index builder | ✅ embedded (arm64/x86-64 Linux, arm64 macOS, x86-64 Windows) | pure Python only |
| File size | ~1.6 MB | ~200 KB |
| Requirements | Python 3.8+ (Linux needs glibc ≥ 2.17) | Python 3.8+ |

```bash
# Latest (full)
curl -fsSL https://raw.githubusercontent.com/neveltyc/VcdAnalyzer/main/vcd_analyzer.py -o vcd_analyzer.py

# Pinned published release tag (recommended — avoids compatibility surprises from main)
curl -fsSL https://raw.githubusercontent.com/neveltyc/VcdAnalyzer/v1.6.3/vcd_analyzer.py -o vcd_analyzer.py

# Lite (pure Python, no index feature)
curl -fsSL https://raw.githubusercontent.com/neveltyc/VcdAnalyzer/v1.6.3/vcd_analyzer_lite.py -o vcd_analyzer_lite.py

python vcd_analyzer.py --version
```

No pip, no venv, no PyPI. Works anywhere curl and Python 3.8+ are available — CI containers, EDA servers, Docker builds, agent toolchains.

## Commands

| Command | What it does |
|:--------|:-------------|
| `info` | Timescale, signal count, time span, scopes &mdash; the file at a glance |
| `list` | Enumerate signals with path, width, and type |
| `dump` | Print every value change in a time window, in order |
| `summary` | Per-signal stats: active/static, change count, rise/fall edges |
| `snapshot` | What are all known signal values at time T? |
| `compare` | What changed between T1 and T2? |
| `search` | Find intervals where conditions hold, optionally watching related signals |
| `index` | Build the optional `.vcidx` sidecar that makes point queries instant on huge dumps (full variant) |

All commands accept `--json` for structured output; windowed commands (`dump`, `summary`, `search`) accept `--begin` / `--end` time windows with unit suffixes (`fs`, `ps`, `ns`, `us`, `ms`, `s`), and `list` / `dump` / `summary` / `snapshot` / `compare` accept `--filter` with exact-path, substring or glob patterns.
`search` exits 0 when it finds a match and 1 when it finds none; errors exit 2.

Run `python vcd_analyzer.py --help` for the full reference.

## JSON output

Every command emits compact structured JSON under `--json`. Agents and scripts
get raw tick counts (`_ticks`) alongside human-readable times (`_h`).

```bash
python vcd_analyzer.py --json info sim.vcd
python vcd_analyzer.py --json search sim.vcd --condition "state=5" --show data
```

## Large results

Results are capped at 500 rows by default; `--limit 0` lifts the cap. Where an
unlimited result goes is up to you:

- **`--output FILE`** (`-o`) writes the whole result to FILE and prints a
  one-line receipt (lines, bytes, path; a JSON object under `--json`) — the
  way to keep a full dump of a big waveform, or to hand one to an agent.
- **A pipe or redirect** (`| grep`, `| less`, `> file`) streams everything.
- **A terminal** shows the first 1 MiB and then stops with a notice and exit
  status 3: a full dump of a big waveform is hundreds of MB nobody reads on
  screen.

```bash
python vcd_analyzer.py --limit 0 dump sim.vcd --filter 'u_dma.*' -o dma_changes.txt
```

Fully known vector values always print as `decimal (0xhex)`, at any width
and on every Python version.

## The index sidecar (full variant)

- **Explicit or automatic.** `vcd_analyzer.py index sim.vcd` builds `sim.vcd.vcidx`
  (a fraction of a percent of the source; seconds for a 10 GB dump). Or do
  nothing: the first query on an unindexed dump of 10 MiB or more starts a
  background build — the next query is fast. Smaller files are never touched
  automatically (a plain scan answers them in seconds); `index` builds one
  for any size on request. `index --output PATH` writes the sidecar elsewhere
  (PATH must end with `.vcidx`) and symlinks `<file>.vcidx` to it; an existing
  regular file is never removed, and a symlink failure warns without failing.
- **Queries use it automatically** whenever the sidecar is fresh; output is
  identical, only faster (minutes-long point lookups become sub-second).
  A `--begin`/`--end` window reads only the blocks that can hold its signals'
  changes, with the plain parser itself, plus the state before the window —
  so even a window over the whole file costs about what a plain scan does.
- **Block size is automatic.** A point query re-parses the indexed block it
  lands in, so small blocks keep queries fast (~0.1-0.2 s with 1 MiB blocks),
  while the index grows with every (signal, block) pair that saw a change.
  Builds start at 1 MiB and merge neighbouring blocks only while the index
  would exceed 2% of the dump — typical dumps stay at 1 MiB (~0.2% index);
  wide designs with thousands of signals active everywhere coarsen until
  they fit, up to 8 MiB. `index --block-mib N` forces a size.
- **Freshness is `(size, mtime_ns)` plus a content fingerprint** — the
  header records size and mtime, and a footer hashes eight 4 KiB samples
  spread over the source (header and tail included), so a different dump
  copied in with the same size and a preserved mtime (`cp -p`, `rsync -t`,
  tar) is caught too. The check costs a few small reads per query whatever
  the file size. A stale sidecar warns once and the plain parser answers;
  an automatic rebuild is skipped (with a message) while the source looks
  still-open-for-write (mtime < 5 s, an `lsof` holder, or a Windows sharing
  violation). Sidecars written by 1.6.0 carry no fingerprint and are rebuilt.
- **Files next to the dump.** Besides `<file>.vcidx`, a background build
  keeps a few-byte `<file>.vcidx.lock` (its single-flight lock) and writes
  `<file>.vcidx.log` only when it fails; a later successful build removes
  the log.
- On platforms without an embedded native builder, automatic builds are off
  by default (they would only run the much slower pure-Python pass) — the
  `index` command still works there and says which mechanism it used.
- Environment: `VCD_ANALYZER_AUTO_INDEX=0` disables background builds,
  `VCD_ANALYZER_NO_INDEX=1` disables index use entirely,
  `VCD_ANALYZER_INDEX_THREADS=N` caps the native build threads (default
  min(4, cores)).
- The lite variant has none of this and says so explicitly.

## Semantics notes

- **Multiple value changes per timestamp are preserved.** The IEEE 1364 grammar
  allows several value changes to the same signal within one timestamp
  (delta-cycle style writers); `dump` shows all of them in order and `summary`
  counts each transition. A record that only re-asserts a signal's current
  value — a consecutive duplicate, or a `$dumpall`/`$dumpon` checkpoint
  re-emitting the current value — is a no-op and adds no change event (so
  `summary` static/active accounting stays exact).
- **Bit-exploded buses change once per tick.** When several bits of a
  reassembled bus change at the same timestamp, `dump`, `summary` and
  `changed()` see one assembled value, never cross-bit intermediates. A bit
  written twice in one tick is still a delta-cycle step and stays visible.
- **Vector values are compared at full width.** `b11` and `b0011` on a 4-bit
  signal are the same value (IEEE 1364 left-extension), so re-spelling a value
  is not a change.
- **`summary` counts like `changed()`.** A signal's first observation is not
  a change: a signal first seen inside the window takes that value as `init`
  and reports `defined_at`. Event variables count every trigger.
- **Times are exact.** Text output prints every tick digit (`17.534712ms`);
  a time argument that is not a whole number of ticks is rounded and a warning
  goes to stderr. A missing or unparseable `$timescale` falls back to 1ps with
  a stderr warning.
- **`search` conditions are AND clauses; repeating `--condition` ORs them.**
  One `--condition` is a comma-separated AND list of `SIG=VAL`, `SIG!=VAL`,
  `changed(SIG)`, `rise(SIG)`, or `fall(SIG)` terms. Repeat the flag and the
  search holds wherever *any* clause holds (OR-of-ANDs) — one clause per
  channel to find when any handshakes. There is no in-string OR: `|` and `OR`
  inside a condition are ordinary text and are rejected, so a mis-typed boolean
  is an error rather than a confident empty result.
- **`changed(SIG)`, `rise(SIG)`, and `fall(SIG)` are edge predicates**, switching
  `search` to event mode (instants instead of intervals). Every clause must
  then carry one, or none may. `changed(SIG)` fires on any genuine transition;
  `rise(SIG)` and `fall(SIG)` require a 1-bit logic signal and match clean
  `0->1` and `1->0` edges only (excluding `x`/`z`, matching `summary`'s
  `rise_count`/`fall_count`). Multiple edge terms in one clause (such as
  `rise(req),rise(ack)`) require all of them to occur on one tick. Level terms
  in the clause read the tick's **settled** state, so the answer never depends
  on the order same-tick records happen to be written in; the transitioning
  signal itself reads the value it took **at that edge** (note `"changed(s),s=1"`
  also matches `x->1` and `z->1`; use `rise(s)` for strict `0->1`).
- **Condition matching follows a signal's declared type.** A real/realtime
  signal is compared numerically (`dac=3.14`, `dac=100`), never as a bit
  string — its `%g` text would otherwise read as binary, making `dac=4` match
  a real 100.0. An event variable has no level, so `ev=1` is refused with a
  pointer to `changed(ev)`.
- **Search time windows.** With no `--end`, the effective end is the file's last
  timestamp, and a `--begin` past it is an error. With an explicit `--end`
  beyond the last timestamp, the last known state is extended into the window
  (the same last-known-value persistence used by `snapshot`/`compare`).

## Single file, zero dependencies

Both files are single files with no third-party Python dependencies. The full
`vcd_analyzer.py` additionally embeds compressed native index-builder libraries,
loaded through a C ABI and checksum-verified, and falls back to pure Python
when none matches the platform; `vcd_analyzer_lite.py` is pure Python only.
No pip install, no virtualenv ritual &mdash; drop it anywhere with Python 3.8+
and it works.

## Project layout

```
src/                  Source modules — edit here (Parts 1-9, see _make.py)
_make.py              Assembler: builds both release files from src/ (--check verifies)
vcd_analyzer.py       Release artifact: FULL variant (generated; do not edit)
vcd_analyzer_lite.py  Release artifact: LITE variant, pure Python (generated)
native/               Rust index-builder crate + cross-build script (cargo-zigbuild)
verify/               pytest + unittest test suite
verify/fixtures/      Sanitized VCD waveforms (no private paths)
verify/samples/       Real-world GitHub VCD fixtures for smoke testing
.github/workflows/    CI: release files match src/, native libraries match a fresh build, lint, tests on 3.8 & 3.13
CHANGELOG.md          Compact changelog with links to detailed release notes
```

## Development

Both release files are generated artifacts. Edit the modules under `src/`
(`_preamble.py` holds the docstring, version and imports; the rest follow the
Part numbering in `_make.py`), then regenerate before committing:

```bash
python _make.py        # rebuild vcd_analyzer.py + vcd_analyzer_lite.py
```

CI rejects any commit where a release file differs from a fresh assembly of
`src/`, lints `src/` and both release files, and runs the full test suite on
every push (Linux/macOS/Windows, Python 3.8 and 3.13) — running it locally
first is optional. Only `_preamble.py`
may contain module-level imports — the parts
share one namespace by concatenation, and `_make.py --check` enforces this.

The two variants are assembled from the same `src/` (only the Part-4 slot
differs: the lite build carries an explicit stub that errors clearly on
anything index-related) and can never diverge silently — `_make.py --check`
rejects a drifted release file, and CI enforces it.

Without `native/dist/`, `_make.py` reuses the libraries already embedded in
`vcd_analyzer.py`, so Python-only changes need no Rust toolchain. The native
libraries are built with a pinned toolchain (Rust 1.96.0 from
`native/rust-toolchain.toml`, zig 0.16.0, cargo-zigbuild 0.24.0):

```bash
pip install ziglang==0.16.0 cargo-zigbuild==0.24.0
sh native/build_all.sh                        # -> native/dist/
python _make.py                               # embed them
python _make.py --check-native native/dist    # embedded == this build?
```

CI's `native` job runs the same build on every push and fails when the
embedded libraries differ from it. Its `native-dist` artifact is the build
to embed after changing `native/` (unzip it into `native/dist/`, then
`python _make.py`). Builds with the pinned toolchain are byte-identical
everywhere, except that zig's Mach-O linker gives the macOS library a fresh
`LC_UUID` on every build; `--check-native` compares it with that UUID and
the code signature over it excluded.

## Tests

```bash
# Full pytest suite (requires pytest; pytest-xdist's -n auto runs it in parallel)
python -m pytest verify/ -q -n auto

# unittest only (stdlib, no extra installs)
python -m unittest discover -s verify -p "test_cli.py"
```

Covers helpers, parser internals, command functions, text/JSON modes, CLI
subprocess smoke, and three external real-world VCD samples.

## Agent skill

This repository includes a [skill/SKILL.md](skill/SKILL.md) for AI coding agents
(Codex, Claude Code, etc.). Install it directly from this repo and your agent
will know how to use all eight commands, pick the right one for each task,
parse JSON output, and follow proven debug workflows.

The skill covers the full command reference, decision tree, five workflow
patterns, condition syntax, error recovery, and environment variable tuning.

Per-release details live in [CHANGELOG.md](CHANGELOG.md) and on the
[GitHub Releases](https://github.com/neveltyc/VcdAnalyzer/releases) page.

## License

MIT &mdash; see [LICENSE](LICENSE). &copy; 2026 neveltyc
