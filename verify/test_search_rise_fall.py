"""The `rise(SIG)` and `fall(SIG)` edge predicates (event mode).

Contracts:
* Strict 2-state clean edges on 1-bit logic signals only: `rise(SIG)` matches
  `0 -> 1` and `fall(SIG)` matches `1 -> 0` — excluding initial definitions
  (`None -> *`) and every `x`/`z` transition (`x -> 1`, `z -> 1`, `0 -> x`,
  `x -> 0`, `z -> 0`, `1 -> z`), matching `summary`'s `rise_count`/`fall_count`.
* Non-1-bit-logic targets (multi-bit vectors, synthesized bit-buses,
  `real`/`realtime` signals even when declared with width 1, and `event`
  variables) are rejected at resolve time with exit status 2.
* Contradictory or redundant edge/level combinations in one AND clause
  (`rise(s),fall(s)`, `rise(s),changed(s)`, `rise(s),s=0`, `fall(s),s=1`,
  `s=0,s=1`, `s!=b?`, including via signal aliases) are rejected at resolve
  time rather than silently returning "No event".
* Full (indexed) and lite variants produce byte-identical output and exit codes.
"""
import contextlib
import io
import subprocess
import sys

import pytest

import vcd_analyzer as va
from conftest import SCRIPT, load_json_stdout, minimal_vcd, ns, run_cli, write_vcd

LITE = SCRIPT.parent / 'vcd_analyzer_lite.py'


# Exhaustive 4-state transition timeline for 1-bit wire `s` (plus alias `s_al`)
# and helper signals:
#   #0   s=x, ready=1, ack=0        (initial x -- not an edge)
#   #10  s: x -> 1                  (NOT rise; changed(s),s=1 DOES match here)
#   #20  s: 1 -> 0                  (FALL #1)
#   #30  s: 0 -> z                  (NOT rise/fall)
#   #40  s: z -> 1                  (NOT rise; changed(s),s=1 DOES match here)
#   #50  s: 1 -> x                  (NOT fall)
#   #60  s: x -> 0                  (NOT fall; changed(s),s=0 DOES match here)
#   #70  s: 0 -> 1                  (RISE #1, ready=1)
#   #80  s: 1 -> 1 (re-assert)      (no-op)
#   #90  s: 1 -> z -> 0             (1->z then z->0: NEITHER is fall)
#   #100 s: 0 -> 1, ready: 1 -> 0   (RISE #2; settled ready=0)
#   #110 s: 1 -> 0, ack: 0 -> 1     (FALL #2 + ack RISE on one tick)
DECLS = (
    '$var wire 1 ! s $end\n'
    '$var wire 1 ! s_al $end\n'
    '$var wire 1 " ready $end\n'
    '$var wire 1 # ack $end\n'
    '$var reg 4 $ state $end\n'
    '$var wire 1 % bus [0] $end\n'
    '$var wire 1 & bus [1] $end\n'
    '$var wire 1 \' solo [5] $end\n'
    '$var real 64 ( r64 $end\n'
    '$var real 1 ) r1 $end\n'
    '$var realtime 64 + rt64 $end\n'
    '$var realtime 1 , rt1 $end\n'
    '$var event 1 * ev $end\n'
)
DATA = (
    '#0\nx!\n1"\n0#\nb0000 $\n0%\n0&\n0\'\nr0.0 (\nr0.0 )\nr0.0 +\nr0.0 ,\n'
    '#10\n1!\n'
    '#20\n0!\n'
    '#30\nz!\n'
    '#40\n1!\n'
    '#50\nx!\n'
    '#60\n0!\n'
    '#70\n1!\n1\'\n'
    '#80\n1!\n'
    '#90\nz!\n0!\n'
    '#100\n1!\n0"\n'
    '#110\n0!\n1#\nb0101 $\n'
)


@pytest.fixture
def vcd(tmp_path):
    return write_vcd(tmp_path, minimal_vcd(DECLS, DATA))


def search(vcd_path, condition, **kw):
    v = va.VCDParser(str(vcd_path))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        va.cmd_search(v, ns(json=True, condition=condition, **kw))
    return load_json_stdout(buf.getvalue())


def times(res):
    return [e['time_ticks'] for e in res['events']]


# --- strict 0->1 and 1->0 semantics -----------------------------------------

def test_rise_matches_clean_0_to_1_only(vcd):
    res = search(vcd, ['rise(tb.s)'])
    assert res['mode'] == 'event'
    assert times(res) == [70, 100]
    assert [e['values']['tb.s'] for e in res['events']] == ['1', '1']
    assert res['changed'] == ['tb.s']
    assert res['show'] == ['tb.s']
    assert res['condition_resolved'] == 'rise(tb.s)'
    # Contrast: changed(s),s=1 also hits x->1 (#10) and z->1 (#40).
    assert times(search(vcd, ['changed(tb.s),tb.s=1'])) == [10, 40, 70, 100]


def test_fall_matches_clean_1_to_0_only(vcd):
    res = search(vcd, ['fall(tb.s)'])
    assert res['mode'] == 'event'
    assert times(res) == [20, 110]
    assert [e['values']['tb.s'] for e in res['events']] == ['0', '0']
    assert res['condition_resolved'] == 'fall(tb.s)'
    # Contrast: changed(s),s=0 also hits x->0 (#60) and z->0 (#90).
    assert times(search(vcd, ['changed(tb.s),tb.s=0'])) == [20, 60, 90, 110]


def test_late_first_definition_is_not_an_edge(tmp_path):
    # Signal `a` is never assigned at #0; its first observation `1` at #10 has
    # prev=None, so neither rise() nor fall() fires until a later transition.
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 1 ! a $end\n', '#0\n#10\n1!\n#20\n0!\n#30\n1!\n'))
    assert times(search(p, ['rise(a)'])) == [30]
    assert times(search(p, ['fall(a)'])) == [20]


def test_unmerged_single_bit_select_is_allowed(vcd):
    # A lone 1-bit bit-select (`solo[5]`, not synthesized into a multi-bit bus)
    # is a 1-bit scalar wire and supports rise()/fall().
    assert times(search(vcd, ['rise(solo)'])) == [70]


def test_escaped_identifier_starting_with_edge_prefix_via_scope_path(tmp_path):
    # Scope-qualified level term `tb.rise(a)=1` does not begin with `rise(` and
    # still reaches an escaped signal named `rise(a)`.
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 1 ! \\rise(a) $end\n$var wire 1 " \\fall(b) $end\n',
        '#0\n0!\n1"\n#10\n1!\n0"\n#20\n0!\n1"\n'))
    r = search(p, ['tb.\\rise(a)=1'])
    assert [(x['begin_ticks'], x['end_ticks']) for x in r['intervals']] == [(10, 20)]
    assert times(search(p, ['rise(tb.\\rise(a))'])) == [10]
    assert times(search(p, ['fall(tb.\\fall(b))'])) == [10]


def test_case_insensitive_and_whitespace_trimmed(vcd):
    res = search(vcd, ['  RISE(  tb.s  ) '])
    assert times(res) == [70, 100]
    assert res['condition_resolved'] == 'rise(tb.s)'
    res_f = search(vcd, ['Fall( tb.s )'])
    assert times(res_f) == [20, 110]
    assert res_f['condition_resolved'] == 'fall(tb.s)'


def test_text_mode_output_for_rise_and_no_match(vcd):
    hit = run_cli(['search', vcd, '--condition', 'rise(tb.s)'])
    assert hit.returncode == 0
    assert 'Found: 2 event(s)' in hit.stdout
    assert 'T=70ns' in hit.stdout and 'tb.s=1' in hit.stdout

    miss = run_cli(['search', vcd, '--condition', 'rise(tb.s)', '--begin', '10ns', '--end', '65ns'])
    assert miss.returncode == 1
    assert 'No event in 10ns..65ns where rise(tb.s).' in miss.stdout


# --- intra-tick delta sequences & record-order independence ------------------

def test_intra_tick_glitches_and_x_detour(tmp_path):
    # #10: 0->1->0->1 (two rises, one fall); #20: 1->x->0 (neither); #30: 0->x->1 (neither).
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 1 ! s $end\n',
        '#0\n0!\n#10\n1!\n0!\n1!\n#20\nx!\n0!\n#30\nx!\n1!\n'))
    r = search(p, ['rise(s)'])
    assert times(r) == [10, 10]
    assert [e['values']['tb.s'] for e in r['events']] == ['1', '1']
    f = search(p, ['fall(s)'])
    assert times(f) == [10]
    assert [e['values']['tb.s'] for e in f['events']] == ['0']


def test_level_terms_use_settled_state_independent_of_write_order(tmp_path):
    swapped = DATA.replace('#100\n1!\n0"\n', '#100\n0"\n1!\n')
    a = write_vcd(tmp_path, minimal_vcd(DECLS, DATA), name='a.vcd')
    b = write_vcd(tmp_path, minimal_vcd(DECLS, swapped), name='b.vcd')
    for cond in (['rise(tb.s),ready=1'], ['rise(tb.s),ready=0'],
                 ['fall(tb.s),ack=1'], ['fall(tb.s), rise(ack)']):
        assert search(a, cond) == search(b, cond), cond
    assert times(search(a, ['rise(tb.s),ready=1'])) == [70]
    assert times(search(a, ['rise(tb.s),ready=0'])) == [100]


def test_multi_edge_coincidence_values_monotonicity_and_or_combinations(tmp_path):
    # At #10 `req` pulses 0->1->0 (settled 0) while `ack` rises 0->1;
    # at #20 `req` has x->1 while `ack` rises 0->1 (NOT rise(req));
    # at #30 both fall 1->0; at #40 both rise 0->1.
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 1 ! req $end\n$var wire 1 " ack $end\n',
        '#0\n0!\n0"\n#10\n1!\n0!\n1"\n#15\nx!\n0"\n#20\n1!\n1"\n#30\n0!\n0"\n#40\n1!\n1"\n'))

    # Shown values and verbose meta reflect the matched edge ('1' for rise),
    # never the post-pulse settled '0' at #10.
    res = search(p, ['rise(req),rise(ack)'], verbose=True)
    assert times(res) == [10, 40]
    for ev in res['events']:
        assert ev['values'] == {'tb.ack': '1', 'tb.req': '1'}
        assert ev['meta']['tb.req']['raw'] == '1'

    # Monotonicity: rise(req) is a strict subset of changed(req),req=1 — both
    # hit #10's 0->1->0 pulse with identical values, while #20's x->1 hits
    # changed(req),req=1 only.
    r_impl = search(p, ['rise(req),rise(ack),req=1'])
    c_impl = search(p, ['changed(req),rise(ack),req=1'])
    assert times(r_impl) == [10, 40]
    assert times(c_impl) == [10, 20, 40]
    assert r_impl['events'][0]['values'] == c_impl['events'][0]['values'] == {
        'tb.ack': '1', 'tb.req': '1'}

    # OR of `fall(req)` and `rise(req),rise(ack)` at #10 emits two distinct
    # snapshots (`req=0` for the fall and `req=1` for the rising coincidence).
    both = search(p, ['fall(req)', 'rise(req),rise(ack)'])
    t10_vals = [e['values'] for e in both['events'] if e['time_ticks'] == 10]
    assert t10_vals == [{'tb.ack': '1', 'tb.req': '0'}, {'tb.ack': '1', 'tb.req': '1'}]

    # OR of `rise(req)` and `rise(req),rise(ack)` deduplicates identical rows.
    dedup = search(p, ['rise(req)', 'rise(req),rise(ack)'])
    assert [(e['time_ticks'], e['values']) for e in dedup['events']] == [
        (10, {'tb.ack': '1', 'tb.req': '1'}),
        (40, {'tb.ack': '1', 'tb.req': '1'}),
    ]

    # OR of two multi-edge clauses that both hold on #10's pulse emits both.
    two_multi = search(p, ['rise(req),rise(ack)', 'fall(req),rise(ack)'])
    assert [(e['time_ticks'], e['values']) for e in two_multi['events']] == [
        (10, {'tb.ack': '1', 'tb.req': '1'}),
        (10, {'tb.ack': '1', 'tb.req': '0'}),
        (40, {'tb.ack': '1', 'tb.req': '1'}),
    ]

    assert times(search(p, ['fall(req),fall(ack)'])) == [30]


def test_multi_edge_dedup_is_commutative_and_show_independent(tmp_path):
    # Tick #10: `a` pulses 0->1->0 (settled 0), `b` and `c` rise 0->1, `d` -> 5.
    # Omitting pulsing edge signal `a` from --show must neither break OR
    # commutativity nor change the event count compared to default --show.
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 1 ! a $end\n$var wire 1 " b $end\n'
        '$var wire 1 # c $end\n$var reg 4 $ d $end\n',
        '#0\n0!\n0"\n0#\nb0 $\n#10\n1!\n0!\n1"\n1#\nb101 $\n'))
    ab_bc_d = search(p, ['rise(tb.a),rise(tb.b)', 'rise(tb.b),rise(tb.c)'], show='tb.d')
    bc_ab_d = search(p, ['rise(tb.b),rise(tb.c)', 'rise(tb.a),rise(tb.b)'], show='tb.d')
    assert times(ab_bc_d) == times(bc_ab_d) == [10, 10]
    a_or_bc_default = search(p, ['rise(tb.a)', 'rise(tb.b),rise(tb.c)'])
    a_or_bc_d = search(p, ['rise(tb.a)', 'rise(tb.b),rise(tb.c)'], show='tb.d')
    assert times(a_or_bc_default) == times(a_or_bc_d) == [10, 10]


def test_or_clauses_and_deduplication(vcd):
    # Clean rises OR clean falls == [20, 70, 100, 110], all x/z edges excluded.
    assert times(search(vcd, ['rise(tb.s)', 'fall(tb.s)'])) == [20, 70, 100, 110]
    # Overlapping OR clauses (`rise(s)` OR `changed(s)`) must not double-emit #70/#100.
    assert times(search(vcd, ['rise(tb.s)', 'changed(tb.s)'])) == [
        10, 20, 30, 40, 50, 60, 70, 90, 90, 100, 110]
    # Alias-duplicate clauses fold silently.
    res = search(vcd, ['rise(tb.s)', 'rise(tb.s_al)'])
    assert res['condition_resolved'] == 'rise(tb.s)'
    assert times(res) == [70, 100]


def test_window_boundary_at_begin(vcd):
    # An edge landing exactly at --begin is in-window and uses the baseline at t0-1.
    assert times(search(vcd, ['rise(tb.s)'], begin='70ns', end='100ns')) == [70, 100]
    assert times(search(vcd, ['rise(tb.s)'], begin='10ns', end='65ns')) == []
    assert times(search(vcd, ['fall(tb.s)'], begin='20ns', end='20ns')) == [20]


# --- parse and resolve-time rejections (exit 2) -----------------------------

@pytest.mark.parametrize('cond,msg', [
    ('rise()', 'requires a signal'),
    ('fall(  )', 'requires a signal'),
    ('rise(tb.s)=1', 'takes no comparison'),
    ('fall(tb.s)!=0', 'takes no comparison'),
    ('rise(tb.s) OR fall(tb.s)', 'repeat --condition to OR clauses'),
    ('rise(tb.s)|rise(ack)', 'repeat --condition to OR clauses'),
    ('rise(tb.s)=rise(ack)', 'takes no comparison'),
    ('rise(tb.s,ack)', 'exactly one signal'),
    ('fall(tb.s', 'exactly one signal'),
    ('rose(tb.s)', r'rise\(SIG\), or fall\(SIG\)'),
    ('posedge(tb.s)', r'rise\(SIG\), or fall\(SIG\)'),
])
def test_syntax_errors_rejected(vcd, cond, msg):
    with pytest.raises(va._ConditionParseError, match=msg):
        search(vcd, [cond])


@pytest.mark.parametrize('cond,msg', [
    ('rise(state)', '4-bit signal tb.state; rise\\(\\) requires a 1-bit logic signal'),
    ('fall(state)', '4-bit signal tb.state; fall\\(\\) requires a 1-bit logic signal'),
    ('rise(bus)', '2-bit signal tb.bus\\[1:0\\]; rise\\(\\) requires a 1-bit logic signal'),
    ('rise(r64)', 'real signal tb.r64; rise\\(\\) requires a 1-bit logic signal'),
    ('fall(r1)', 'real signal tb.r1; fall\\(\\) requires a 1-bit logic signal'),
    ('rise(rt64)', 'real signal tb.rt64; rise\\(\\) requires a 1-bit logic signal'),
    ('fall(rt1)', 'real signal tb.rt1; fall\\(\\) requires a 1-bit logic signal'),
    ('rise(ev)', r'event variable tb\.ev.*use changed\(tb\.ev\)'),
    ('fall(ev)', r'event variable tb\.ev.*use changed\(tb\.ev\)'),
])
def test_non_scalar_logic_signals_rejected(vcd, cond, msg):
    with pytest.raises(va._ConditionParseError, match=msg):
        search(vcd, [cond])
    r = run_cli(['search', vcd, '--condition', cond])
    assert r.returncode == 2


@pytest.mark.parametrize('cond,msg', [
    ('rise(tb.s),fall(tb.s)', 'cannot combine rise\\(tb\\.s\\) and fall\\(tb\\.s\\)'),
    ('fall(tb.s),rise(tb.s_al)', 'cannot combine rise\\(tb\\.s\\) and fall\\(tb\\.s\\)'),
    ('rise(tb.s),changed(tb.s)', 'already implies changed\\(tb\\.s\\)'),
    ('changed(tb.s_al),fall(tb.s)', 'already implies changed\\(tb\\.s\\)'),
    ('rise(tb.s),tb.s=0', 'conflicts with rise\\(tb\\.s\\)'),
    ('tb.s_al=0,rise(tb.s)', 'conflicts with rise\\(tb\\.s\\)'),
    ('rise(tb.s),tb.s=b00', 'conflicts with rise\\(tb\\.s\\)'),
    ('rise(tb.s),tb.s=x', 'conflicts with rise\\(tb\\.s\\)'),
    ('rise(tb.s),tb.s=z', 'conflicts with rise\\(tb\\.s\\)'),
    ('rise(tb.s),tb.s!=1', 'conflicts with rise\\(tb\\.s\\)'),
    ('rise(tb.s),tb.s!=-1', 'conflicts with rise\\(tb\\.s\\)'),
    ('fall(tb.s),tb.s=1', 'conflicts with fall\\(tb\\.s\\)'),
    ('fall(tb.s),tb.s=-1', 'conflicts with fall\\(tb\\.s\\)'),
    ('tb.s=1,fall(tb.s)', 'conflicts with fall\\(tb\\.s\\)'),
    ('fall(tb.s),tb.s=x', 'conflicts with fall\\(tb\\.s\\)'),
    ('fall(tb.s),tb.s!=0', 'conflicts with fall\\(tb\\.s\\)'),
    ('tb.s!=b?', "all-don't-care mask"),
    ('changed(tb.s),tb.s!=b?', "all-don't-care mask"),
    ('state!=b????', "all-don't-care mask"),
    ('changed(tb.s),tb.s=0,tb.s=1', 'conflicting conditions on tb.s'),
    ('rise(tb.s),ready=0,ready=1', 'conflicting conditions on tb.ready'),
    ('tb.s=x,tb.s!=0', 'conflicting conditions on tb.s'),
    ('state=1,state=2', 'conflicting conditions on tb.state'),
    ('state=b1???,state=b0???', 'conflicting conditions on tb.state'),
    ('state=b000?,state!=0,state!=1', 'conflicting conditions on tb.state'),
    ('r64=1.5,r64=2.0', 'conflicting conditions on tb.r64'),
])
def test_same_clause_contradictions_rejected_at_resolve_time(vcd, cond, msg):
    with pytest.raises(va._ConditionParseError, match=msg):
        search(vcd, [cond])
    r = run_cli(['search', vcd, '--condition', cond])
    assert r.returncode == 2


@pytest.mark.parametrize('cond,expected', [
    ('rise(tb.s),tb.s=1', [70, 100]),
    ('rise(tb.s),tb.s=-1', [70, 100]),
    ('rise(tb.s),tb.s=b01', [70, 100]),
    ('rise(tb.s),tb.s!=0', [70, 100]),
    ('rise(tb.s),tb.s=b?', [70, 100]),
    ('fall(tb.s),tb.s=0', [20, 110]),
    ('fall(tb.s),tb.s!=1', [20, 110]),
    ('rise(tb.s),rise(tb.s_al)', [70, 100]),
])
def test_compatible_same_signal_terms_allowed(vcd, cond, expected):
    assert times(search(vcd, [cond])) == expected


@pytest.mark.parametrize('edge', ['rise(tb.s)', 'fall(tb.s)'])
def test_mixing_edge_and_level_clauses_rejected(vcd, edge):
    with pytest.raises(va._ConditionParseError, match=r'cannot mix changed\(\)'):
        search(vcd, [edge, 'ready=1'])


# --- full (indexed) vs lite CLI byte-exact parity ---------------------------

def _run_script(script, args):
    return subprocess.run([sys.executable, '-S', str(script)] + list(map(str, args)),
                          text=True, capture_output=True, timeout=20)


def test_full_indexed_and_lite_cli_byte_identical(tmp_path):
    # Pad data so the sidecar passes the usage gate when queried via CLI.
    body = DATA + ''.join('#{}\n{}\n'.format(200 + i, '1!' if i % 2 == 0 else '0!')
                          for i in range(40000))
    src = write_vcd(tmp_path, minimal_vcd(DECLS, body), name='big.vcd')
    assert _run_script(SCRIPT, ['index', src, '--block-mib', '1']).returncode == 0

    invocations = [
        ['search', src, '--condition', 'rise(tb.s)', '--end', '150ns'],
        ['--json', 'search', src, '--condition', 'fall(tb.s)', '--end', '150ns'],
        ['--json', 'search', src, '--condition', 'rise(tb.s)', '--begin', '10ns', '--end', '65ns'],
        ['search', src, '--condition', 'rise(tb.s),fall(tb.s)'],
        ['search', src, '--condition', 'rise(state)'],
    ]
    expected_codes = [0, 0, 1, 2, 2]
    for args, code in zip(invocations, expected_codes):
        full = _run_script(SCRIPT, args)
        lite = _run_script(LITE, args)
        assert full.returncode == code, (args, full.stderr)
        assert (full.returncode, full.stdout, full.stderr) == (
            lite.returncode, lite.stdout, lite.stderr), args
