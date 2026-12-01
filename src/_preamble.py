#!/usr/bin/env python3
"""VCD waveform analyzer for Agent-based RTL debug.

Usage: vcd_analyzer [--json] <command> <file> [options]

Commands:
  info       <file>                               File overview (timescale, signal count, time span, scopes)
  list       <file> [--filter K1,K2]               List signals with path and bit width
  dump       <file> [--begin T] [--end T] [--filter K1,K2]   Print signal value changes in time order
  summary    <file> [--begin T] [--end T] [--filter K1,K2]   Per-signal stats: change count, unique values, static detection
  snapshot   <file> --at T [--filter K1,K2]        Known signal values at a given time point
  compare    <file> --at T1,T2 [--filter K1,K2]    Diff signal values between two time points
  search     <file> --condition C [--condition C ...] [--show K1,K2] [--begin T] [--end T]
                                                        Conditional search and associated signal observation
  index      <file> [--block-mib N] [--threads N] [--force] [--output PATH]
                                                        Build the optional .vcidx sidecar (full variant)

Global options:
  --json       Output compact structured JSON instead of text (time fields include *_ticks)
  --limit N    Max rows/records to emit; default 500; 0 = unlimited.
               Streaming commands stop after detecting the first unshown result.
  --verbose    Show extra fields; if --limit is omitted, disables truncation
  -o FILE      (query commands) Write the result to FILE; stdout gets a one-line receipt.
               On an interactive terminal, stdout output stops after 1 MiB (exit status 3);
               pipes and redirects receive everything.

Exit status: 0 = success (search: found), 1 = search found nothing, 2 = error,
             3 = terminal output cut.

Argument formats:
  <file>          VCD file path
  --filter K1,K2  Comma-separated, case-insensitive patterns. A full signal path selects
                  that signal only (top.sig3, not top.sig30); other plain text matches as
                  a substring; patterns containing * or ? use glob match.
                  e.g. --filter clk,rst   --filter '*_valid,*_ready,*_data'   --filter 'top.u_dma.*'
  --begin T       Start time with optional unit suffix: 0, 100ns, 17.5us, 1ms, 500ps, 200fs
  --end T         End time, same format as --begin. Omit for no upper bound
  --at T          Time point for snapshot. For compare: two points comma-separated: --at 17.5us,17.7us
  --condition C   One comma-separated AND clause. Each term is a level comparison
                  (SIG=VAL, SIG==VAL, SIG!=VAL) or an edge predicate (changed(SIG),
                  rise(SIG), fall(SIG)).
                  Condition signal patterns must match exactly one signal.
                  SIG!=VAL does not match x/z/undef; use SIG=x to search unknown.
                  Values: decimal 5, hex 0x5, binary b0101, 4-state b1x0z, real 3.14.
                  '?' in a binary literal is a don't-care bit: status=b?????1?? tests bit 2
                  of an 8-bit bus (a short literal pads with 0, so write every bit).
                  A negative decimal (-5) on a logic signal means its two's-complement
                  bit pattern in the declared width (cnt=-1 on 32 bits = 0xffffffff).
                  The value must fit the signal width (state=99 on 4 bits is an error).
                  A logic signal takes bit/numeric targets, a real signal decimal/real ones;
                  an event variable has no level -- ask changed(SIG) instead.
                  REPEAT the flag to OR the clauses (OR-of-ANDs): the search holds
                  wherever ANY clause holds, e.g. one clause per channel to find when
                  any handshakes. There is no in-string OR ('|' / 'OR' / parentheses).
  --show K1,K2    Optional associated signals to display while condition holds;
                  segment mode splits whenever shown values change.

  changed(SIG)    Edge predicate terms. Any edge term switches search to event mode
  rise(SIG)       (instants, not intervals); every clause must then carry one, or
  fall(SIG)       none may. changed(SIG) fires on any genuine transition (first
                  observed values and t=0 initialization are not transitions; VCD
                  event variables count each trigger). rise(SIG) and fall(SIG)
                  require a 1-bit logic signal and match clean 0->1 and 1->0
                  transitions only (excluding x/z, matching summary's rise_count
                  and fall_count). With no --show, event mode shows the edge
                  signals. Multiple edge terms in one clause (e.g. rise(req),rise(ack))
                  require all of them to occur on the same tick.
                  Level terms in the clause read the tick's SETTLED state, so the
                  answer does not depend on the order same-tick records happen to
                  be written in; the transitioning signal itself reads the value it
                  took AT that edge.

Examples:
  vcd_analyzer info sim.vcd
  vcd_analyzer list sim.vcd --filter tdata,tvalid,tready
  vcd_analyzer dump sim.vcd --begin 17.5us --end 17.6us --filter clk,rst,state
  vcd_analyzer summary sim.vcd --filter dll_st,locked
  vcd_analyzer snapshot sim.vcd --at 17.55us --filter init_done,state
  vcd_analyzer compare sim.vcd --at 17.535us,17.56us --filter init_done,link_active,state
  vcd_analyzer search sim.vcd --condition "state=5"
  vcd_analyzer search sim.vcd --condition "arvalid=1,arready=1" --show araddr,arlen,arid
  vcd_analyzer search sim.vcd --condition "changed(data_out),valid=0" --show data_out,valid
  vcd_analyzer search sim.vcd --condition "ch0_valid=1,ch0_ready=1" --condition "ch1_valid=1,ch1_ready=1"
  vcd_analyzer search sim.vcd --condition "valid=x"
  vcd_analyzer --json summary sim.vcd --filter tvalid,tready

Notes:
  search requires at least one observed value_change in the VCD data section;
  empty waveforms are reported as an input/data issue rather than as a false
  "no match" result.

  Search time windows: with no --end, the effective end is the file's last timestamp.
  With an explicit --end beyond the last timestamp, the last known state is
  extended into that window (the same last-known-value persistence used by
  snapshot/compare); a --begin past the last timestamp without --end is an
  error, while with --end it simply queries the extended window.

  Value-change fidelity: multiple value changes to a signal within one
  timestamp (legal per IEEE 1364-2005, e.g. delta-cycle style writers) are all
  emitted, in order. A record that merely re-asserts a signal's current value
  -- a consecutive duplicate, or a $dumpall/$dumpon checkpoint re-emitting the
  current value -- is a no-op and adds no change event. search's event mode
  reports one event per qualifying transition record on the same basis; a
  clause requiring SEVERAL signals to transition together reports the tick once,
  since coincidence is a property of the tick rather than of any one record.
"""

__version__ = '1.6.2'

import sys
import os
import re
import math
import decimal
import json
import argparse
import tempfile
# -- full variant only: index engine (_make.py drops this block from lite) --
import bisect
import codecs
import hashlib
import mmap
import struct
import subprocess
import time
from array import array
# -- end full variant only --
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache

