---
name: vcd-waveform-debug
description: VCD waveform analysis for RTL debug. Use when the user has a .vcd file and wants to inspect, search, compare, or summarize digital simulation waveforms. Triggers include any mention of VCD files, waveform analysis, signal dump inspection, RTL debug, simulation results, value change dump, or specific VCD signal queries like "what is the value of X at time Y", "when does valid go high", "compare state at T1 vs T2", "find all AXI handshakes". Also triggers when the user uploads a .vcd file or references one by path. Do NOT use for FSDB, SHM, WLF, or other proprietary waveform formats — those require vendor tools to convert to VCD first.
---

# VCD Waveform Analyzer — Agent Skill

## What this tool does

`vcd_analyzer.py` is a single-file, zero-dependency Python CLI that parses IEEE 1364 VCD files and exposes eight commands. It streams value changes, handles QuestaSim bit-exploded buses and Extended VCD port states, and applies resource limits to malformed/hostile inputs.

All commands support `--json` for structured output. **Always use `--json` when calling from an agent.**

## Setup (one-time)

```bash
curl -fsSL https://raw.githubusercontent.com/neveltyc/VcdAnalyzer/v1.6.3/vcd_analyzer.py -o vcd_analyzer.py
python3 vcd_analyzer.py --version   # expect: vcd_analyzer 1.6.3
```

No pip install, no virtualenv, no dependencies. Python 3.8+. (A
`vcd_analyzer_lite.py` pure-Python build exists; the file above is the
full variant with the index feature.)

## Decision tree: which command to use

```
User wants to know...
├─ "What's in this VCD file?"
│   └─ info           → file overview, signal count, time span, scopes
├─ "What signals exist?" / "Find signals matching X"
│   └─ list           → signal paths with width and type
├─ "What happened between T1 and T2?"
│   └─ dump           → raw value-change events in time order
├─ "Which signals are active/static?"
│   └─ summary        → per-signal change count, rise/fall edges, unique values
├─ "What is the value of X at time T?"
│   └─ snapshot       → all known signal values at one time point
├─ "What changed between T1 and T2?"
│   └─ compare        → diff of signal values at two time points
├─ "When does condition C hold?" / "Find handshakes" / "Find state=X"
│   └─ search         → condition-based search with three sub-modes:
│       ├─ interval   → time ranges where condition is true (no --show)
│       ├─ segment    → intervals + observed signal values (with --show)
│       └─ event      → per-transition snapshots (with changed/rise/fall)
└─ "This dump is GB-scale and I will query it repeatedly"
    └─ index          → build the .vcidx sidecar once (or let the first
                        query build it in the background); all later
                        queries are instant. Transparent: output is
                        identical, only faster.
```

## Command reference

### Universal options (apply to every command)

| Option | Effect |
|---|---|
| `--json` | **Always use this.** Compact JSON to stdout. |
| `--limit N` | Max results. Default 500. `--limit 0` = unlimited. |
| `-o FILE`, `--output FILE` | (Query commands only) Write the result to FILE; stdout gets a one-line receipt (`{"output","bytes","lines"}` under `--json`). Use with `--limit 0`. On `index`, `--output PATH` sets the `.vcidx` sidecar path. |
| `--verbose` | Extra fields (width, type, raw values). Disables default limit. |

### Time argument format

Bare integer = raw VCD ticks. With unit suffix = converted exactly using the file's `$timescale`; a value that is not a whole number of ticks is rounded and a warning is printed on stderr.

Valid: `0`, `100ns`, `17.5us`, `1ms`, `500ps`, `200fs`, `.5ns`
Invalid: `10.5` (ambiguous — use `10.5ns`), `5 ns` (no space allowed), `1_0`, `١٢` (ASCII digits only)

### Filter pattern format (`--filter`)

Comma-separated, case-insensitive. A full signal path selects that signal only; other plain text = substring match. `*` and `?` = glob (but `[` is literal, safe for bus ranges like `data[7:0]`).

```
--filter clk,rst                       # substring: matches tb.clk, tb.rst_n
--filter tb.sig3                       # exact path: tb.sig3 only (not tb.sig30)
--filter 'tb.sig3*'                    # glob: tb.sig3, tb.sig30, tb.sig31, ...
--filter '*_valid,*_ready'             # glob: matches any signal ending in _valid or _ready
--filter 'top.u_dma.*'                # glob: all signals under top.u_dma scope
```

---

### 1. info — file overview

```bash
python3 vcd_analyzer.py --json info <file>
```

Key JSON fields: `signal_count`, `time_min_ticks`, `time_max_ticks`, `duration_h`, `timescale`, `scopes[]`, `version` (simulator ID), `var_types` (wire/reg/real counts), `synthesized_buses` (auto-reassembled bit-exploded buses).

**Use first on any new VCD file** to learn the time range, signal count, scope hierarchy, and timescale before issuing further commands.

### 2. list — find signals

```bash
python3 vcd_analyzer.py --json list <file> [--filter K1,K2]
```

Key JSON fields: `signals[].path`, `signals[].width`, `signals[].type`, `total`, `aliases_total`.

Signal paths use dot-separated scope hierarchy: `tb.u_cpu.u_alu.result[31:0]`.

### 3. dump — raw value changes

```bash
python3 vcd_analyzer.py --json dump <file> [--begin T] [--end T] [--filter K1,K2]
```

Key JSON fields: `events[].time_ticks`, `events[].time_h`, `events[].path`, `events[].value`.

Values are formatted: scalars as `0`/`1`/`x`/`z`, vectors as `decimal (0xhex)`, 4-state vectors as `b01xz`, reals as float strings, events as `triggered`.

**Always provide `--begin` and `--end`** to avoid dumping the entire file. **Always provide `--filter`** to avoid flooding output with every signal.

### 4. summary — signal activity overview

```bash
python3 vcd_analyzer.py --json summary <file> [--begin T] [--end T] [--filter K1,K2]
```

Key JSON fields: `rows[].path`, `rows[].kind` (`active`/`static`), `rows[].changes`, `rows[].rise_count`/`fall_count` (1-bit logic signals only; null for event variables, real/realtime signals, and multi-bit vectors), `rows[].init`, `rows[].last`, `rows[].unique`, `rows[].defined_at_ticks` (present when the signal was first observed inside the window; that first value is `init`, not a change). Event variables count every trigger.

Use to quickly identify which signals are toggling in a time window and which are stuck.

### 5. snapshot — signal values at a point

```bash
python3 vcd_analyzer.py --json snapshot <file> --at T [--filter K1,K2]
```

Key JSON fields: `signals[].path`, `signals[].value`. Also `known` (how many have values) and `undefined` (selected but never assigned).

### 6. compare — diff between two times

```bash
python3 vcd_analyzer.py --json compare <file> --at T1,T2 [--filter K1,K2]
```

Key JSON fields: `diffs[].path`, `diffs[].at_t1`, `diffs[].at_t2`. Only signals whose value differs are included.

### 7. index — build the acceleration sidecar (full variant)

```bash
python3 vcd_analyzer.py index <file> [--block-mib N] [--threads N] [--force] [--output PATH]
```

Builds `<file>.vcidx`. Every query command then uses it automatically when
fresh — output unchanged, big-dump point queries become sub-second. If you
never run it, the first query on a file of 10 MiB or more starts a
background build by itself (`VCD_ANALYZER_AUTO_INDEX=0` disables; on platforms without an
embedded native builder automatic builds are off by default — run `index`
explicitly, which reports the slower pure-Python mechanism). Rebuild is
skipped with a message while the dump still looks open for writing. A sidecar
whose source changed (size, mtime or sampled content) is ignored and rebuilt.
A failed background build leaves `<file>.vcidx.log`. Key JSON fields:
`builder`, `index_bytes`, `blocks`, `block_bytes`, `build_s`. Leave `--block-mib` unset:
the block size is chosen automatically (1 MiB, larger — up to 8 MiB — only when
the index would exceed 2% of the dump).

### 8. search — condition-based query (three modes)

This is the most powerful command. Mode is selected by which options are present:

#### Interval mode (no `--show`, no edge term)

"When is the condition true?"

```bash
python3 vcd_analyzer.py --json search <file> --condition "state=5" [--begin T] [--end T]
python3 vcd_analyzer.py --json search <file> --condition "valid=1,ready=1" [--begin T] [--end T]
```

Returns `intervals[]` with `begin_ticks`, `begin_h`, `end_ticks`, `end_h`.

#### Segment mode (with `--show`)

"When is the condition true, and what are the observed signal values during each sub-interval?"

```bash
python3 vcd_analyzer.py --json search <file> --condition "arvalid=1,arready=1" --show araddr,arlen,arid
```

Returns `segments[]` with `begin_h`, `end_h`, `values: {path: formatted_value}`. A new segment starts whenever any `--show` signal changes value while the condition remains true.

**This is the primary tool for protocol transaction extraction** — e.g., capturing every AXI handshake with its address and length.

**Important:** the JSON output key differs by mode — `intervals` (no `--show` or edge term), `segments` (with `--show`, no edge term), `events` (with `changed()`, `rise()`, or `fall()`). Always check the `mode` field.

#### Event mode (with `changed(SIG)`, `rise(SIG)`, or `fall(SIG)`)

"Show me a snapshot each time a specific signal transitions, while the condition holds."

```bash
python3 vcd_analyzer.py --json search <file> --condition "changed(data_out),valid=1" --show data_out,valid
python3 vcd_analyzer.py --json search <file> --condition "rise(clk),valid=1" --show data_out
```

Returns `events[]` with `time_ticks`, `time_h`, `values: {path: formatted_value}`, plus a `changed[]` array echoing the resolved edge signals.

An event fires for each qualifying transition of an edge signal (not initial assignment, not a same-value re-dump, not `t=0` initialization) while the rest of that clause holds:
- **`changed(SIG)`** fires on any genuine transition (and on each trigger of an `event` variable).
- **`rise(SIG)`** and **`fall(SIG)`** require a **1-bit logic signal** and match strict **`0→1`** and **`1→0`** transitions only — transitions involving `x` or `z` (`x→1`, `z→1`, `x→0`, `z→0`) do not match, matching `summary`'s `rise_count`/`fall_count`.

If `--show` is omitted, the edge signals become the show list.

- **Multiple edge terms in one clause** (`changed(a),changed(b)` or `rise(req),rise(ack)`) require all of them to occur on the **same tick**, and report that tick once.
- **Level terms read the tick's settled state**, so the result never depends on the order same-tick records happen to be written in. The transitioning signal itself reads the value it took **at that edge** — note `"changed(s),s=1"` (or `s!=0`) also matches `x→1` and `z→1`, so use `rise(s)` / `fall(s)` when you want strict `0→1` / `1→0` edges.
- **Every clause must carry an edge term (`changed()`, `rise()`, or `fall()`), or none may.** Mixing is an error: an edge clause fires at ticks while a level-only clause spans time.

### Condition syntax

One `--condition` is a comma-separated **AND** clause. Each term is `SIGNAL=VALUE`, `SIGNAL==VALUE`, `SIGNAL!=VALUE`, `changed(SIGNAL)`, `rise(SIGNAL)`, or `fall(SIGNAL)`.

- Signal pattern must match **exactly one** signal (use `list` first to find the right path).
- Values: decimal (`5`, `255`), hex (`0xff`), binary (`b1010`, `0b1010`), 4-state (`b1x0z`), the literal `x`/`z`, or a real number (`3.14`, `1e-9`).
- **Negative values:** a real signal takes a negative real (`dac=-1.5`). On a logic signal a negative decimal (`cnt=-1`, `sbyte=-5`) means its **two's-complement bit pattern in the declared width** — VCD records no signedness, so this applies to `integer` and `reg signed` alike (both dump as raw bits). A value outside the width's signed range is rejected. Displayed values stay unsigned (`-1` on 32 bits shows as `4294967295`).
- **Don't-care bits:** `?` in a binary literal matches any bit value, as in a Verilog `casez` item — `status=b?????1??` holds wherever bit 2 of an 8-bit `status` is 1, and `state=b10??` on a 4-bit `state` tests its top two bits. A short literal still pads with `0` (so `b1??` on 8 bits requires the top five bits to be 0): check the width with `list` and write every bit. `?` needs the `b`/`0b` prefix and works only on logic signals. Under `!=`, an `x`/`z` sitting under a `?` does not block a match; only the cared bits must be known.
- A 4-state target may carry extra leading zeros beyond the signal width (`b00000001xxxx` on an 8-bit bus); any `1`/`x`/`z` above the width never matches.
- Matching follows the signal's **declared type**: a logic signal takes bit/numeric targets; a real/realtime signal is compared numerically (never as a bit string); an **event variable has no level** — `ev=1` is refused with a pointer to `changed(ev)`.
- `!=` does **not** match `x`/`z`/undefined. Unknown is not evidence of difference. To find unknowns, use `signal=x`.
- **OR: repeat the flag.** `--condition A --condition B` holds wherever *either* clause holds (OR-of-ANDs) — one clause per channel to find when any handshakes. Duplicate clauses (identical, term-order permuted, or alias-equivalent) fold silently. Cost scales with the distinct signals referenced, not the clause count.
- **There is no in-string OR.** `|`, `OR`, and parentheses inside a condition are ordinary text and are **rejected** — so a mis-typed boolean is an error, not a confident empty result. Any target the tool cannot use (`state=IDLE`, `state=nan`) is likewise rejected rather than silently unmatched.

```bash
# When does ANY channel handshake?
python3 vcd_analyzer.py --json search <file> --condition "ch0_valid=1,ch0_ready=1" \
                                             --condition "ch1_valid=1,ch1_ready=1"
```

---

## Workflow patterns

### Pattern 1: First contact with a VCD file

```
1. info           → learn time range, signal count, scopes, timescale
2. list           → find signals of interest (use --filter to narrow)
3. summary        → identify active vs static signals in the relevant window
4. dump or search → drill into specifics
```

### Pattern 2: "What happened at time T?"

```
1. snapshot --at T                          → see all values at that moment
2. dump --begin T-delta --end T+delta       → see what changed around T
3. compare --at T-delta,T+delta             → diff view of the window
```

### Pattern 3: Protocol transaction extraction (e.g., AXI)

```
1. list --filter '*valid,*ready,*addr,*data,*len'   → find channel signals
2. search --condition "arvalid=1,arready=1" --show araddr,arlen
   → extract all read-address handshakes with address and burst length
3. search --condition "wvalid=1,wready=1" --show wdata,wstrb
   → extract all write-data beats
```

### Pattern 4: Find when a signal enters an unexpected state

```
1. search --condition "state=x"             → find when state goes unknown
2. search --condition "error!=0"            → find when error is asserted (excludes x/z)
3. snapshot --at <first_hit_time>           → see full system state at that moment
4. dump --begin <before_hit> --end <first_hit> --filter relevant_signals
   → trace what led to the bad state
```

### Pattern 5: Clock and reset sanity check

```
1. summary --filter clk,rst,reset          → check toggle counts and rise/fall edges
   → clk should be active with balanced rise/fall
   → rst should be static after initial assertion
```

---

## Environment variables

For exceptionally large VCD files, tune resource limits:

| Variable | Default | Effect |
|---|---|---|
| `VCD_ANALYZER_MAX_VARS` | 1,000,000 | Max `$var` declarations |
| `VCD_ANALYZER_MAX_REASSEMBLE_BITS` | 65,536 | Max bits per bit-exploded bus |
| `VCD_ANALYZER_MAX_DATA_TOKEN_LEN` | 1,048,576 | Max characters per header or data token |
| `VCD_ANALYZER_AUTO_INDEX` | 1 | `0` disables background index building |
| `VCD_ANALYZER_NO_INDEX` | unset | `1` never uses index sidecars |
| `VCD_ANALYZER_INDEX_THREADS` | min(4, cores) | Native index-build thread cap |

Increase the resource limits if the tool reports `too many $var declarations`
or `bit-exploded group has more than N bits`.

---

## Important behaviors to know

### `--json` placement

`--json` can appear before or after the subcommand:

```bash
python3 vcd_analyzer.py --json info sim.vcd
python3 vcd_analyzer.py info sim.vcd --json
```

### Output truncation

Default `--limit` is 500 results. If `truncated: true` appears in JSON output, there are more results, and a `hint` field spells out what to do about it. Use `--limit 0` for unlimited, or increase the limit. The `total_is_exact` field tells you whether `total` is the true count or a lower bound (streaming commands stop counting after the first unshown result). In text mode a clipped result ends with a `>> TRUNCATED: ...` line.

Unlimited `dump` JSON and `search` output spool result rows to temporary files; sufficient temporary disk space is required.

**Never read an unlimited result into your context.** With `--limit 0`, write it to a file and inspect it with `grep`/`head`:

```bash
python3 vcd_analyzer.py --json --limit 0 dump sim.vcd --filter 'u_dma.*' -o /tmp/dma.json
```

A terminal shows at most 1 MiB of output (then `>> OUTPUT CUT` and exit status 3); pipes and redirects are not capped.

### Time fields in JSON

Every time value carries two canonical fields:
- `*_ticks`: integer, raw VCD timestamp (use for computation)
- `*_h`: human-readable string with unit (use for display to user)

Some commands also keep an unsuffixed legacy field (`events[].time` in `dump` is an integer equal to `*_ticks`; `time_min`/`time_max`/`duration` in `info`, `window.begin`/`end` and `first_at`/`last_at` in `summary`, `at` in `snapshot`, and `t1`/`t2` in `compare` are formatted strings equal to `*_h`). Always prefer `*_ticks` and `*_h`.

### Value formatting

- 1-bit: `0`, `1`, `x`, `z`
- Multi-bit clean: `decimal (0xhex)` — e.g., `255 (0xff)`
- Multi-bit with unknowns: `b01xz` prefix notation
- Real/realtime: float string as-is from simulator, including non-finite `inf`/`nan` (C99 allows implementation-defined payloads such as `nan(ind)`; kept verbatim)
- Event type: `triggered`

### Filter vs condition signal matching

`--filter`, `--show`, and `--condition` all use the same matcher (an exact full path wins). `--filter` allows multiple matches (returns all hits).
`--condition` signal patterns must resolve to **exactly one** signal. If ambiguous, the error message lists matching candidates — use a more specific path.

### Bit-exploded bus reassembly

QuestaSim writes a 32-bit bus as 32 separate 1-bit `$var` declarations with `[N]` suffixes. The tool auto-reassembles these into a single `bus[31:0]` signal; a contiguous run that does not start at bit 0 (for example bits 8..15) becomes the part-select `bus[15:8]`. Gapped or single bit-selects stay individual `bus[N]` signals. All bits of one bus that change at the same timestamp are reported as one event. The `info` command reports `synthesized_buses` count. This is transparent — reassembled buses appear as normal multi-bit signals in all commands.

---

## Error handling

Errors go to stderr and exit with code 2. The error message is a single human-readable line starting with `Error:`. `search` exits 0 when it found something and 1 when it found nothing (like grep). Common errors:

| Error | Cause | Fix |
|---|---|---|
| `condition signal pattern 'X' matches no signals` | Signal name not found | Use `list` to find correct path |
| `condition signal pattern 'X' matches N signals` | Ambiguous pattern | Use full path from `list` output |
| `invalid target 'X'` | Target the tool cannot use, often a mis-typed in-string OR | Repeat `--condition` to OR; write a decimal/hex/binary/4-state/real value |
| `... has no level; use changed(...)` | Level comparison or `rise()`/`fall()` on an event variable | Ask `changed(SIG)` instead |
| `... requires a 1-bit logic signal` | `rise()`/`fall()` on a multi-bit vector or real signal | Use `changed(SIG)` or pick a 1-bit signal |
| `cannot combine ...` / `... conflicts with rise(...)` / `conflicting conditions on ...` | Contradictory or redundant edge/level terms on one signal in one AND clause (e.g. `rise(s),fall(s)`, `rise(s),changed(s)`, `rise(s),s=0`, `s=0,s=1`) | Repeat `--condition` to OR clauses, or remove the conflicting/redundant term |
| `cannot mix changed()/rise()/fall() and level-only --condition clauses` | Some clauses have an edge term, some do not | Give every clause an edge term, or run two searches |
| `--changed was removed` | Pre-1.5.0 flag | Write `--condition "changed(SIG)"` |
| `end time must be >= begin time` | Reversed time range | Swap begin/end |
| `cannot open VCD file` | File not found | Check path |
| `... is not a VCD file` | Input has no `$var` and no `$enddefinitions` | Pass a VCD (convert other formats first) |
| `... does not fit signal ...` / `... cannot match signal ...` | Target wider than the signal (`state=99` on 4 bits) | Check the width with `list` |
| `compares real signal ... against a bit pattern` | Binary/hex target on a real signal | Write a decimal or real number |
| `VCD data section contains no value changes` | Empty or header-only VCD | File may be incomplete |

---

## What this tool does NOT do

- Does not read FSDB, SHM, WLF, or any non-VCD format (convert to VCD first using vendor tools)
- Does not modify or write VCD files
- Does not support OR *inside* a condition string (repeat `--condition` instead)
- Does not support arithmetic expressions in conditions (no `addr > 0xff`)
- Does not support bit-select in show/condition (no `data[7:4]=0xF` — filter by the full signal)
- Does not provide waveform visualization (text/JSON only)
- Default limit is 500 — always check `truncated` field and increase `--limit` if needed
