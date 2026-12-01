import vcd_analyzer as va
from conftest import write_vcd, minimal_vcd, ns, load_json_stdout


def _vcd(tmp_path):
    return write_vcd(tmp_path, minimal_vcd(
        '$var event 1 ! ev $end\n$var wire 1 " late $end\n$var wire 1 # a $end\n'
        '$var wire 1 $ once $end\n',
        '#0\n0#\n1!\n#5\n1!\n#10\n1!\n1"\n#15\n1!\n1#\n1$\n#20\n0"\n'))


def _rows(capsys, v, **kw):
    va.cmd_summary(v, ns(json=True, **kw))
    return {r['path']: r for r in load_json_stdout(capsys.readouterr().out)['rows']}


def _search_count(capsys, v, sig, pred='changed', **kw):
    va.cmd_search(v, ns(json=True, condition=['{}({})'.format(pred, sig)], **kw))
    return load_json_stdout(capsys.readouterr().out)['total']


def test_summary_counts_match_search_changed(tmp_path, capsys):
    v = va.VCDParser(str(_vcd(tmp_path)))
    rows = _rows(capsys, v)
    for sig in ('ev', 'late', 'a', 'once'):
        assert rows['tb.' + sig]['changes'] == _search_count(capsys, v, 'tb.' + sig), sig
    for sig in ('late', 'a', 'once'):
        assert rows['tb.' + sig]['rise_count'] == _search_count(capsys, v, 'tb.' + sig, 'rise'), sig
        assert rows['tb.' + sig]['fall_count'] == _search_count(capsys, v, 'tb.' + sig, 'fall'), sig
    assert rows['tb.ev']['changes'] == 4          # every trigger, including #0
    assert rows['tb.ev']['rise_count'] is None
    assert rows['tb.late']['changes'] == 1        # 1->0 only
    assert rows['tb.late']['defined_at_ticks'] == 10
    assert rows['tb.once']['kind'] == 'static'    # defined once, never changed
    assert rows['tb.once']['value'] == '1'


def test_summary_rise_fall_counts_match_search_across_4state_windows(tmp_path, capsys):
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 1 ! s $end\n',
        '#0\nx!\n#5\n1!\n#10\n0!\n#15\nz!\n#20\n0!\n#25\n1!\n#30\n0!\n1!\n#35\n1!\n',
    ), name='four.vcd')
    v = va.VCDParser(str(p))
    for win in ({}, {'begin': '5', 'end': '30'}, {'begin': '10', 'end': '25'},
                {'begin': '30', 'end': '30'}):
        r = _rows(capsys, v, **win)['tb.s']
        assert r['changes'] == _search_count(capsys, v, 'tb.s', 'changed', **win), win
        assert r['rise_count'] == _search_count(capsys, v, 'tb.s', 'rise', **win), win
        assert r['fall_count'] == _search_count(capsys, v, 'tb.s', 'fall', **win), win


def test_summary_rise_fall_null_on_width1_real_and_undefined_event(tmp_path, capsys):
    p = write_vcd(tmp_path, minimal_vcd(
        '$var real 1 ! r1 $end\n$var event 1 " uev $end\n$var real 1 # ur1 $end\n',
        '#0\nr0 !\n#10\nr1 !\n',
    ), name='w1real.vcd')
    v = va.VCDParser(str(p))
    rows = _rows(capsys, v, verbose=True)
    for name in ('tb.r1', 'tb.uev', 'tb.ur1'):
        assert rows[name]['rise_count'] is None, name
        assert rows[name]['fall_count'] is None, name


def test_summary_window_counts_match_search(tmp_path, capsys):
    v = va.VCDParser(str(_vcd(tmp_path)))
    rows = _rows(capsys, v, begin='5', end='15')
    for sig in ('ev', 'late', 'a'):
        assert rows['tb.' + sig]['changes'] == _search_count(
            capsys, v, 'tb.' + sig, begin='5', end='15'), sig


def test_unique_count_for_long_values(tmp_path):
    """Values longer than 32 characters are counted by digest: repeats are
    still one value, distinct ones still distinct."""
    a, b, c = '1' * 64, '10' * 32, '0' * 63 + '1'
    p = write_vcd(tmp_path, minimal_vcd(
        '$var wire 64 ! v [63:0] $end\n',
        '#0\nb0 !\n#1\nb{a} !\n#2\nb{b} !\n#3\nb{a} !\n#4\nb{c} !\n#5\nb{b} !\n'.format(
            a=a, b=b, c=c)))
    v = va.VCDParser(str(p))
    rows, _undefined, _counts = va._summary_rows(v, 0, None, None)
    assert rows[0]['changes'] == 5
    assert rows[0]['unique'] == 4  # 0, a, b, c
