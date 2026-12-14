from telemetry.modeler import CLOSE_AFTER_NS, closed

END = 1_708_148_591 * 10**9


def test_trace_closes_three_event_minutes_after_its_last_span():
    assert closed(END, END + CLOSE_AFTER_NS, None)
    assert not closed(END, END + CLOSE_AFTER_NS - 1, None)


def test_idle_source_closes_every_trace():
    assert closed(END, END + 1, e_ns=END + 1)
    assert not closed(END, END + 2, e_ns=END + 1)
