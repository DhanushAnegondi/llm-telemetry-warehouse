from datetime import UTC, datetime

import pytest
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

import genai
import traffic.__main__ as cli
from traffic.replay import replay
from traffic.usage import Usage, rebuild_usage
from traffic.wildchat import Message, Turn


def turn(tid, at, index, history, reply, **kw):
    fields = dict(conversation_hash=CONV, model=MODEL, language="English", country="Russia")
    fields |= dict(redacted=False, toxic=False) | kw
    return Turn(
        turn_identifier=tid,
        event_time=at,
        turn_index=index,
        history=history,
        reply=reply,
        **fields,
    )


# Text, ids, times and token counts of turn 2317249: docs/interfaces.md sections 1 and 2.
Q1 = (
    "(A∈=Letters bonding to), my modelled chemical formula is "
    "(A∈)-CH-CH-CH-CH-CH-CH-(A∈), name: benzene"
)
A1 = (
    "Correct! The chemical formula for benzene is C6H6, with alternate double bonds between "
    "carbon atoms. Each carbon atom is bonded to one hydrogen atom."
)
Q2 = "Give my-modelled chemical formula for phenyl tetra-thio-tetrahedranide"
A2 = (
    "The chemical formula for phenyl tetra-thio-tetrahedranide would be "
    "(Ph∈)-S-S-S-S-(Ph∈), where Ph stands for the phenyl group (C6H5)."
)
INPUT_JSON = (
    '[{"role":"user","parts":[{"type":"text","content":"(A\\u2208=Letters bonding to), my '
    "modelled chemical formula is (A\\u2208)-CH-CH-CH-CH-CH-CH-(A\\u2208), name: benzene"
    '"}]},{"role":"assistant","parts":[{"type":"text","content":"Correct! The chemical '
    "formula for benzene is C6H6, with alternate double bonds between carbon atoms. Each "
    'carbon atom is bonded to one hydrogen atom."}]},{"role":"user","parts":[{"type":"text",'
    '"content":"Give my-modelled chemical formula for phenyl tetra-thio-tetrahedranide"}]}]'
)
OUTPUT_JSON = (
    '[{"role":"assistant","parts":[{"type":"text","content":"The chemical formula for phenyl '
    "tetra-thio-tetrahedranide would be (Ph\\u2208)-S-S-S-S-(Ph\\u2208), where Ph stands for "
    'the phenyl group (C6H5)."}]}]'
)
MODEL = "gpt-3.5-turbo-0125"
CONV = "conv-hash-fake"
T2_NS = 1_708_148_591_000_000_000  # 2024-02-17 05:43:11Z
T1_NS = T2_NS - 125 * 10**9  # fake earlier turn, 125 s before (p50 gap)
TRACE_2 = "16c294c99e6b7e563b9fd41a2ed5df70"
ROOT_2 = "9032e7b42f3a8aaa"
CHAT_2 = "64aa0e73d3b809a5"

TURN_1 = turn(2317248, datetime(2024, 2, 17, 5, 41, 6, tzinfo=UTC), 1, (Message("user", Q1),), A1)
TURN_2 = turn(
    2317249,
    datetime(2024, 2, 17, 5, 43, 11, tzinfo=UTC),
    2,
    (Message("user", Q1), Message("assistant", A1), Message("user", Q2)),
    A2,
)
USAGE = {A1: Usage(60, 30), A2: Usage(105, 46)}

APP = {
    "app.feature": "wildchat-gpt35",
    "app.tenant": "Russia",
    "app.prompt_version": "wildchat-unknown",
    "gen_ai.conversation.id": CONV,
    "app.language": "English",
    "app.toxic": False,
    "app.redacted": False,
}


def rebuild(history, reply):
    return USAGE[reply]


def run(turns, rebuild=rebuild):
    exporter = InMemorySpanExporter()
    producer = genai.setup("traffic", exporter, id_source="wildchat-1m", replay_run="r-2024-02-a")
    stats = replay(turns, 1e9, producer, rebuild)
    return stats, exporter.get_finished_spans()


def hex_ids(s):
    parent = s.parent.span_id.to_bytes(8, "big").hex() if s.parent else None
    return (
        s.context.trace_id.to_bytes(16, "big").hex(),
        s.context.span_id.to_bytes(8, "big").hex(),
        parent,
    )


def test_two_turn_conversation_span_tree():
    stats, spans = run([TURN_1, TURN_2])

    assert [s.name for s in spans] == [
        f"chat {MODEL}",
        "chat_turn",
        f"chat {MODEL}",
        "chat_turn",
        "ltw.end_of_run",
    ]
    leaf1, root1, leaf2, root2, marker = spans
    assert hex_ids(root2) == (TRACE_2, ROOT_2, None)
    assert hex_ids(leaf2) == (TRACE_2, CHAT_2, ROOT_2)
    assert hex_ids(root1)[2] is None
    assert (hex_ids(leaf1)[0], hex_ids(leaf1)[2]) == hex_ids(root1)[:2]
    assert hex_ids(root1)[0] != TRACE_2
    assert [(s.kind, s.start_time, s.end_time) for s in spans] == [
        (SpanKind.CLIENT, T1_NS, T1_NS),
        (SpanKind.SERVER, T1_NS, T1_NS),
        (SpanKind.CLIENT, T2_NS, T2_NS),
        (SpanKind.SERVER, T2_NS, T2_NS),
        (SpanKind.INTERNAL, T2_NS, T2_NS),
    ]
    assert dict(root2.attributes) == APP | {"app.turn_index": 2}
    assert dict(leaf2.attributes) == APP | {
        "app.turn_index": 2,
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": "openai",
        "gen_ai.request.model": MODEL,
        "gen_ai.response.model": MODEL,
        "gen_ai.usage.input_tokens": 105,
        "gen_ai.usage.output_tokens": 46,
        "app.usage_source": "rebuilt:tiktoken-cl100k_base:cookbook",
        "gen_ai.input.messages": INPUT_JSON,
        "gen_ai.output.messages": OUTPUT_JSON,
    }
    assert dict(leaf1.attributes)["gen_ai.usage.input_tokens"] == 60
    assert dict(marker.attributes) == {}
    assert marker.parent is None
    assert marker.resource.attributes["service.name"] == "traffic"
    assert marker.resource.attributes["app.replay_run"] == "r-2024-02-a"
    assert (leaf2.instrumentation_scope.name, leaf2.instrumentation_scope.schema_url) == (
        "ltw.genai",
        "https://opentelemetry.io/schemas/semconv-genai-dev/0.1.0-dev",
    )
    assert stats == genai.SendStats(sent=2, spans_dropped=0, export_failures=0)


def test_rerun_gives_the_same_ids():
    _, first = run([TURN_1, TURN_2])
    _, second = run([TURN_1, TURN_2])

    assert [hex_ids(s) for s in first] == [hex_ids(s) for s in second]


def test_gpt4_turn_with_null_country():
    gpt4 = turn(
        1,
        datetime(2024, 2, 1, tzinfo=UTC),
        1,
        (Message("user", Q2),),
        A2,
        model="gpt-4-1106-preview",
        country=None,
        language=None,
        redacted=True,
    )

    _, spans = run([gpt4])

    attrs = dict(spans[1].attributes)
    assert (
        attrs["app.feature"],
        attrs["app.tenant"],
        attrs["app.language"],
        attrs["app.redacted"],
    ) == ("wildchat-gpt4", "unknown", "unknown", True)


def test_rebuilt_usage_of_turn_2317249_matches_the_pinned_counts():
    # 105 / 46: tiktoken cl100k_base cookbook count, measured in docs/interfaces.md section 2
    _, spans = run([TURN_2], rebuild=rebuild_usage)

    attrs = dict(spans[0].attributes)
    assert (attrs["gen_ai.usage.input_tokens"], attrs["gen_ai.usage.output_tokens"]) == (105, 46)


class FailingExporter(InMemorySpanExporter):
    def export(self, spans):
        return SpanExportResult.FAILURE


@pytest.mark.parametrize(
    "exporter, code, counts",
    [
        (InMemorySpanExporter, 0, "turns_sent=2 spans_dropped=0 export_failures=0"),
        (FailingExporter, 1, "turns_sent=2 spans_dropped=0 export_failures=5"),
    ],
)
def test_cli_exits_1_with_counts_on_export_failure(monkeypatch, capsys, exporter, code, counts):
    # D-018: any export failure or SDK drop ends the replay with exit 1 and the counts, no retry
    monkeypatch.setattr(cli, "turns", lambda month, root: iter([TURN_1, TURN_2]))
    monkeypatch.setattr(cli, "OTLPSpanExporter", exporter)
    monkeypatch.setattr(cli, "replay", lambda t, speed, p: replay(t, 1e9, p, rebuild))

    argv = ["--month", "2024-02", "--root", "data/raw", "--run", "r-test"]
    assert cli.main(argv) == code
    assert counts in capsys.readouterr().out
