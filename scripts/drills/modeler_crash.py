from collections import Counter

from scripts.drills.common import eq
from scripts.drills.pipeline import replay_bodies, scratch

from telemetry import modeler

NAME = "Modeler crash mid-upsert"
TURNS = 50


class KilledInsideThePass:
    def __init__(self, conn) -> None:
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def execute(self, query, *args, **kw):
        if query == modeler._sql("rebuild_hourly"):
            raise RuntimeError("killed inside the pass transaction")
        return self._conn.execute(query, *args, **kw)


def checks(rows_after_crash, marks_after_crash, recovered, clean, max_revision):
    return [
        eq("rows_after_crash", 0, len(rows_after_crash)),
        eq("watermarks_after_crash", 0, marks_after_crash),
        eq("recovered_except_all_clean", 0, sum((Counter(recovered) - Counter(clean)).values())),
        eq("clean_except_all_recovered", 0, sum((Counter(clean) - Counter(recovered)).values())),
        eq("max_revision", 1, max_revision),
    ]


def snapshot(s):
    cur = s.owner.execute("select * from mart.trace order by trace_id")
    names = [c.name for c in cur.description]
    keep = [i for i, n in enumerate(names) if n != "closed_at"]
    return [tuple(r[i] for i in keep) for r in cur.fetchall()]


def run(args):
    marks = "select count(*) from ops.job_watermark where job like 'modeler.%'"
    with scratch("mcrash") as s:
        s.publish(replay_bodies(TURNS, "r-drill-mcrash"))
        s.land()
        try:
            modeler.run_pass(KilledInsideThePass(s.conn), s.lake)
        except RuntimeError as e:
            print(f"injected: {e}")
        else:
            raise AssertionError("the injected kill did not fire")
        crashed, left = snapshot(s), s.rows(marks)[0][0]
        s.model()
        recovered = snapshot(s)
        revision = s.rows("select max(revision) from mart.trace")[0][0]
        s.owner.execute("truncate mart.trace, mart.cost_hourly, mart.cost_daily")
        s.owner.execute("delete from ops.job_watermark where job like 'modeler.%'")
        s.model()
        clean = snapshot(s)
    want = checks(crashed, left, recovered, clean, revision)
    return [eq("hand_traces_recovered", TURNS, len(recovered)), *want]
