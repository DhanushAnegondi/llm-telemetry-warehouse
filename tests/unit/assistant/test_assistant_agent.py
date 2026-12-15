"""Assistant unit tests. Fake client, no network. Expected values are derived by hand.

Prices (USD per MTok, Haiku 5.5, prompt <= 100K, docs/sources/claude-api.md cl-4):
input 0.10, 5m cache write 0.125, cache read 0.01, output 0.50.
"""

import json
import threading
from datetime import datetime
from decimal import Decimal

import anthropic
import httpx2
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from anthropic.types import CacheCreation, Message, TextBlock, ToolUseBlock, Usage
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import genai
from assistant import __main__ as cli
from assistant import agent


def usage(inp=1000, out=100, read=0, write=0):
    return Usage(
        input_tokens=inp,
        output_tokens=out,
        cache_read_input_tokens=read,
        cache_creation_input_tokens=write,
        cache_creation=CacheCreation(ephemeral_5m_input_tokens=write, ephemeral_1h_input_tokens=0),
    )


def text_msg(text="ok", stop="end_turn", n=1, **kw):
    return Message(
        id=f"msg_{n}",
        type="message",
        role="assistant",
        model="claude-haiku-5-5",
        content=[TextBlock(type="text", text=text)],
        stop_reason=stop,
        usage=usage(**kw),
    )


def tool_msg(n=1, args=None, **kw):
    args = args or {"days_since_delivery": 10, "item_state": "unopened"}
    return Message(
        id=f"msg_{n}",
        type="message",
        role="assistant",
        model="claude-haiku-5-5",
        content=[ToolUseBlock(type="tool_use", id=f"toolu_{n}", name="check_refund", input=args)],
        stop_reason="tool_use",
        usage=usage(**kw),
    )


class FakeClient:
    def __init__(self, *msgs):
        self.msgs = list(msgs)
        self.calls = []
        self.messages = self

    def create(self, **kw):
        kw["messages"] = list(kw["messages"])
        self.calls.append(kw)
        return self.msgs.pop(0)


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines()]


# --- cost and budget -------------------------------------------------------------------------


def test_cost_usd_by_hand():
    # 1000*0.10 + 2000*0.125 + 5000*0.01 + 100*0.50 = 100+250+50+50 = 450 micro-USD
    u = {
        "input_tokens": 1000,
        "output_tokens": 100,
        "cache_creation_input_tokens": 2000,
        "cache_read_input_tokens": 5000,
    }
    assert agent.cost_usd(u) == Decimal("0.00045")


def test_reserve_usd_by_hand():
    # a token is at least one byte: 4000 bytes at the write rate 0.125 = 500; 1000 out * 0.50 = 500
    assert agent.reserve_usd(4000, 1000) == Decimal("0.001")


def test_cost_over_100k_uses_the_upper_price_tier():
    # 150000 * 0.50 + 1000 * 2.50 = 75000 + 2500 micro-USD, and it does not raise
    assert agent.cost_usd({"input_tokens": 150_000, "output_tokens": 1000}) == Decimal("0.0775")


def test_dense_prompt_that_would_overspend_is_refused_before_the_call(tmp_path, spans):
    # 50000 dense bytes can be 50000 tokens: 50000 * 0.125 + 1024 * 0.50 = 6762 micro-USD > 4500
    client = FakeClient(text_msg(inp=45_000, out=1))
    with pytest.raises(agent.BudgetExceeded):
        agent.answer(
            "x" * 50_000,
            "assistant-v1",
            client,
            tmp_path / "u.jsonl",
            budget=agent.Budget("0.0045"),
            producer=spans.producer,
        )
    assert client.calls == []


def test_prompt_bound_over_100k_is_refused_not_priced_in_the_wrong_tier(tmp_path, spans):
    client = FakeClient(text_msg())
    with pytest.raises(agent.Stopped):
        agent.answer(
            "x" * 120_000,
            "assistant-v1",
            client,
            tmp_path / "u.jsonl",
            budget=agent.Budget("1"),
            producer=spans.producer,
        )
    assert client.calls == []


def test_span_gets_usage_and_ids_even_when_the_budget_add_raises(tmp_path, monkeypatch, spans):
    def boom(self, usage):
        raise RuntimeError("budget add failed")

    monkeypatch.setattr(agent.Budget, "add", boom)
    log = tmp_path / "u.jsonl"
    with pytest.raises(RuntimeError):
        agent.answer(
            "hi",
            "assistant-v1",
            FakeClient(text_msg(inp=1200, out=50, read=900)),
            log,
            budget=agent.Budget("1"),
            producer=spans.producer,
        )
    chat = next(s for s in spans.get_finished_spans() if s.name.startswith("chat "))
    assert chat.attributes["gen_ai.usage.input_tokens"] == 2100
    assert chat.attributes["gen_ai.response.id"] == "msg_1"
    assert chat.attributes["gen_ai.response.model"] == "claude-haiku-5-5"
    assert len(lines(log)) == 1


def test_budget_boundary():
    u = {"input_tokens": 1000, "output_tokens": 100}  # 100 + 50 = 150 micro-USD
    b = agent.Budget("0.0003")
    b.add(u)
    b.add(u)  # spent 0.0003
    b.check(Decimal(0))  # equal to the limit is allowed
    with pytest.raises(agent.BudgetExceeded):
        b.check(Decimal("0.000001"))


def test_budget_stops_before_second_call(tmp_path, monkeypatch, spans):
    monkeypatch.setattr(agent, "reserve_usd", lambda size, mt: Decimal("0.0005"))
    client = FakeClient(tool_msg(1), text_msg(n=2))  # each call costs 0.00015
    log = tmp_path / "u.jsonl"
    # call 1: 0 + 0.0005 <= 0.0006 ok; call 2: 0.00015 + 0.0005 = 0.00065 > 0.0006 stop
    with pytest.raises(agent.BudgetExceeded):
        agent.answer(
            "hi",
            "assistant-v1",
            client,
            log,
            budget=agent.Budget("0.0006"),
            producer=spans.producer,
        )
    assert len(client.calls) == 1
    assert len(lines(log)) == 1


def test_budget_allows_exact_fit(tmp_path, monkeypatch, spans):
    monkeypatch.setattr(agent, "reserve_usd", lambda size, mt: Decimal("0.0005"))
    client = FakeClient(tool_msg(1), text_msg(n=2))
    res = agent.answer(
        "hi",
        "assistant-v1",
        client,
        tmp_path / "u.jsonl",
        budget=agent.Budget("0.00066"),
        producer=spans.producer,
    )
    assert len(client.calls) == 2
    assert res.cost_usd == Decimal("0.0003")


# --- usage mapping (D-006) and the usage log ---------------------------------------------------


def test_span_usage_mapping_d006(tmp_path, spans):
    # input 1200 + cache_read 900 + cache_write 0 = 2100 on the span
    client = FakeClient(text_msg(inp=1200, out=50, read=900, write=0))
    agent.answer("hi", "assistant-v1", client, tmp_path / "u.jsonl", producer=spans.producer)
    chat = next(s for s in spans.get_finished_spans() if s.name == "chat claude-haiku-5-5")
    a = chat.attributes
    assert a["gen_ai.usage.input_tokens"] == 2100
    assert a["gen_ai.usage.output_tokens"] == 50
    assert a["gen_ai.usage.cache_read.input_tokens"] == 900
    assert a["gen_ai.usage.cache_write.input_tokens"] == 0
    assert a["app.usage_source"] == "provider"


def test_record_usage_gets_raw_api_numbers(tmp_path, monkeypatch, spans):
    seen = []
    real = genai.record_usage
    monkeypatch.setattr(
        genai, "record_usage", lambda span, *a, **k: (seen.append((a, k)), real(span, *a, **k))
    )
    client = FakeClient(text_msg(inp=1200, out=50, read=900, write=300))
    agent.answer("hi", "assistant-v1", client, tmp_path / "u.jsonl", producer=spans.producer)
    assert seen == [
        (
            (),
            {
                "uncached_input_tokens": 1200,
                "output_tokens": 50,
                "cache_read": 900,
                "cache_write": 300,
            },
        )
    ]


def test_usage_log_line_shape(tmp_path, spans):
    log = tmp_path / "deep" / "usage.jsonl"
    agent.answer(
        "hi",
        "assistant-v1",
        FakeClient(text_msg(inp=1200, out=50, read=900)),
        log,
        producer=spans.producer,
    )
    (line,) = lines(log)
    assert set(line) == {
        "response_id", "model", "trace_id", "span_id", "started_at", "ended_at", "usage",
    }  # fmt: skip
    assert line["response_id"] == "msg_1"
    assert line["model"] == "claude-haiku-5-5"
    assert line["usage"]["input_tokens"] == 1200
    assert line["usage"]["output_tokens"] == 50
    assert line["usage"]["cache_read_input_tokens"] == 900
    assert line["usage"]["cache_creation_input_tokens"] == 0
    assert line["usage"]["cache_creation"] == {
        "ephemeral_5m_input_tokens": 0,
        "ephemeral_1h_input_tokens": 0,
    }
    chat = next(s for s in spans.get_finished_spans() if s.name.startswith("chat "))
    assert line["trace_id"] == f"{chat.context.trace_id:032x}"
    assert line["span_id"] == f"{chat.context.span_id:016x}"
    assert datetime.fromisoformat(line["started_at"]) <= datetime.fromisoformat(line["ended_at"])


def test_log_written_before_record_usage(tmp_path, monkeypatch, spans):
    log = tmp_path / "u.jsonl"
    at_call = []
    real = genai.record_usage

    def spy(span, *a, **k):
        at_call.append(len(log.read_text().splitlines()))
        real(span, *a, **k)

    monkeypatch.setattr(genai, "record_usage", spy)
    agent.answer("hi", "assistant-v1", FakeClient(text_msg()), log, producer=spans.producer)
    assert at_call == [1]


# --- request shape, prompt, tool, spans ----------------------------------------------------------


def test_request_shape_and_cached_system_prompt(tmp_path, spans):
    client = FakeClient(text_msg())
    agent.answer(
        "what is 2+2?", "assistant-v1", client, tmp_path / "u.jsonl", producer=spans.producer
    )
    (req,) = client.calls
    assert req["model"] == "claude-haiku-5-5"
    assert req["max_tokens"] == 1024
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert [t["name"] for t in req["tools"]] == ["check_refund"]
    assert req["messages"] == [{"role": "user", "content": "what is 2+2?"}]
    # a word is at least one token, so 700 words clear the 512-token minimum (cl-2)
    assert len(req["system"][0]["text"].split()) >= 700


def test_prompt_version_is_validated():
    with pytest.raises(ValueError):
        agent.load_system("../agent")


def test_check_refund_by_hand():
    f = agent.check_refund
    assert (f(10, "unopened")["eligible"], f(10, "unopened")["refund_percent"]) == (True, 100)
    assert (f(30, "unopened")["eligible"], f(31, "unopened")["eligible"]) == (True, False)
    assert f(10, "opened")["refund_percent"] == 50
    assert f(15, "opened")["eligible"] is False
    assert f(90, "defective")["refund_percent"] == 100
    assert f(91, "defective")["eligible"] is False
    for bad in [(-1, "opened"), (10, "used"), (True, "opened"), (4000, "opened")]:
        with pytest.raises(ValueError):
            f(*bad)


def test_tool_loop_tree_and_thread(tmp_path, monkeypatch, spans):
    ran_in = []
    real = agent.check_refund

    def spy(days_since_delivery, item_state):
        ran_in.append(threading.current_thread().name)
        return real(days_since_delivery, item_state)

    monkeypatch.setattr(agent, "check_refund", spy)
    client = FakeClient(tool_msg(1), text_msg("done", n=2))
    res = agent.answer(
        "refund?", "assistant-v1", client, tmp_path / "u.jsonl", producer=spans.producer
    )
    assert res.text == "done"
    assert res.calls == 2
    assert ran_in and ran_in[0] != threading.current_thread().name
    # the tool result goes back in one user message with the tool_use id
    (block,) = client.calls[1]["messages"][-1]["content"]
    assert block["type"] == "tool_result" and block["tool_use_id"] == "toolu_1"
    assert block["is_error"] is False
    assert json.loads(block["content"])["refund_percent"] == 100
    fin = spans.get_finished_spans()
    root = next(s for s in fin if s.name == "invoke_agent ltw-assistant")
    kids = sorted((s for s in fin if s is not root), key=lambda s: s.start_time)
    assert [s.name for s in kids] == [
        "chat claude-haiku-5-5", "execute_tool check_refund", "chat claude-haiku-5-5",
    ]  # fmt: skip
    assert {s.parent.span_id for s in kids} == {root.context.span_id}
    assert {s.context.trace_id for s in fin} == {root.context.trace_id}
    ra = root.attributes
    assert ra["gen_ai.operation.name"] == "invoke_agent"
    assert ra["gen_ai.agent.name"] == "ltw-assistant"
    assert (ra["app.feature"], ra["app.tenant"]) == ("assistant", "internal")
    assert ra["app.prompt_version"] == "assistant-v1"
    conv = ra["gen_ai.conversation.id"]
    assert all(s.attributes["gen_ai.conversation.id"] == conv for s in kids if "chat" in s.name)
    ta = kids[1].attributes
    assert (ta["gen_ai.tool.name"], ta["gen_ai.tool.call.id"]) == ("check_refund", "toolu_1")
    assert ta["gen_ai.tool.type"] == "function"
    assert kids[0].attributes["gen_ai.response.id"] == "msg_1"
    assert kids[2].attributes["gen_ai.response.finish_reasons"] == ("end_turn",)


def test_bad_tool_arguments_return_an_error_result(tmp_path, spans):
    bad = tool_msg(1, args={"days_since_delivery": -5, "item_state": "opened"})
    client = FakeClient(bad, text_msg(n=2))
    agent.answer("refund?", "assistant-v1", client, tmp_path / "u.jsonl", producer=spans.producer)
    (block,) = client.calls[1]["messages"][-1]["content"]
    assert block["is_error"] is True


def test_tool_arguments_and_result_are_utf8_json_with_lone_surrogates_replaced(tmp_path, spans):
    args = {"days_since_delivery": 10, "item_state": "\U0001f4f1 555-123-4567 \ud83d"}
    client = FakeClient(tool_msg(1, args=args), text_msg(n=2))
    agent.answer("refund?", "assistant-v1", client, tmp_path / "u.jsonl", producer=spans.producer)
    tool = next(s for s in spans.get_finished_spans() if s.name.startswith("execute_tool"))
    a = tool.attributes
    assert a["gen_ai.tool.call.arguments"] == (
        '{"days_since_delivery":10,"item_state":"\U0001f4f1 555-123-4567 \ufffd"}'
    )
    assert a["gen_ai.tool.call.result"] == (
        "{\"error\":\"item_state must be one of ['defective', 'opened', 'unopened']\"}"
    )
    assert a["app.content.surrogates_replaced"] == 1


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
def test_unfinished_answers_raise(tmp_path, spans, stop):
    with pytest.raises(agent.Stopped):
        agent.answer(
            "hi",
            "assistant-v1",
            FakeClient(text_msg(stop=stop)),
            tmp_path / "u.jsonl",
            producer=spans.producer,
        )


def test_step_limit(tmp_path, spans):
    client = FakeClient(*[tool_msg(i) for i in range(1, 6)])
    log = tmp_path / "u.jsonl"
    with pytest.raises(agent.Stopped):
        agent.answer("loop", "assistant-v1", client, log, producer=spans.producer)
    assert len(client.calls) == 4 and len(lines(log)) == 4


# --- CLI ---------------------------------------------------------------------------------------


def write_wildchat(root, rows):
    conv = [
        [{"role": "user", "content": c}, {"role": "assistant", "content": "x"}] for c, *_ in rows
    ]
    t = pa.table(
        {
            "conversation": conv,
            "language": [r[1] for r in rows],
            "toxic": [r[2] for r in rows],
            "redacted": [r[3] for r in rows],
        }
    )
    pq.write_table(t, root / "train-00000-of-00014.parquet")


ROWS = [
    ("first ok", "English", False, False),
    ("hola", "Spanish", False, False),
    ("rude", "English", True, False),
    ("masked", "English", False, True),
    ("x" * 601, "English", False, False),
    ("", "English", False, False),
    ("second ok", "English", False, False),
    ("third ok", "English", False, False),
]


def test_wildchat_prompts_filters(tmp_path):
    write_wildchat(tmp_path, ROWS)
    assert cli.wildchat_prompts(tmp_path, 2) == ["first ok", "second ok"]


def test_main_needs_the_key_in_the_environment(monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert cli.main(["--n", "1"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_main_stops_at_budget(tmp_path, monkeypatch, capsys, spans):
    write_wildchat(tmp_path, ROWS)
    # a later, smaller prompt would fit (reserve 0.00001): the run must still stop, not skip
    reserves = iter([Decimal("0.0005"), Decimal("0.0005"), Decimal("0.00001")])
    monkeypatch.setattr(agent, "reserve_usd", lambda size, mt: next(reserves))
    monkeypatch.setattr(genai, "setup", lambda *a, **k: spans.producer)
    log = tmp_path / "usage.jsonl"
    client = FakeClient(text_msg(n=1), text_msg(n=2), text_msg(n=3))
    argv = ["--n", "3", "--budget-usd", "0.0006", "--wildchat", str(tmp_path), "--log", str(log)]
    assert cli.main(argv, client=client) == 0
    out = capsys.readouterr().out
    assert "answers=1" in out and "budget_stop=yes" in out
    assert len(lines(log)) == 1


def test_main_counts_traces_answers_stopped_and_calls_apart(tmp_path, monkeypatch, capsys, spans):
    write_wildchat(tmp_path, ROWS)
    monkeypatch.setattr(genai, "setup", lambda *a, **k: spans.producer)
    log = tmp_path / "usage.jsonl"
    client = FakeClient(text_msg(n=1), tool_msg(2), text_msg(n=3), text_msg(stop="max_tokens", n=4))
    argv = ["--n", "3", "--wildchat", str(tmp_path), "--log", str(log), "--budget-usd", "1"]
    assert cli.main(argv, client=client) == 0
    out = capsys.readouterr().out
    assert "traces=3 answers=2 stopped=1 answer_calls=3 budget_stop=no" in out
    assert "sent=3" in out


def test_wildchat_prompts_n_zero_is_zero_prompts(tmp_path):
    write_wildchat(tmp_path, ROWS)
    assert cli.wildchat_prompts(tmp_path, 0) == []


class FailingExporter(InMemorySpanExporter):
    def export(self, spans):
        return SpanExportResult.FAILURE


@pytest.mark.parametrize("exporter, code", [(InMemorySpanExporter, 0), (FailingExporter, 1)])
def test_main_exit_code_follows_the_real_send_stats(tmp_path, monkeypatch, capsys, exporter, code):
    # D-018: export failures end the run with exit 1, real genai.end_of_run, no stubbed stats
    write_wildchat(tmp_path, ROWS)
    monkeypatch.setattr(cli, "OTLPSpanExporter", exporter)
    argv = ["--n", "1", "--wildchat", str(tmp_path), "--log", str(tmp_path / "usage.jsonl")]
    assert cli.main(argv, client=FakeClient(text_msg())) == code
    assert f"export_failures={'0' if code == 0 else '2'}" in capsys.readouterr().out


@pytest.mark.parametrize("flag, tool_parent", [([], True), (["--no-propagate"], False)])
def test_no_propagate_flag_orphans_the_tool_span(tmp_path, monkeypatch, flag, tool_parent):
    write_wildchat(tmp_path, ROWS)
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(cli, "OTLPSpanExporter", lambda: exporter)
    argv = ["--n", "1", "--wildchat", str(tmp_path), "--log", str(tmp_path / "usage.jsonl")]
    client = FakeClient(tool_msg(1), text_msg(n=2))
    assert cli.main(argv + flag, client=client) == 0
    tool = next(s for s in exporter.get_finished_spans() if s.name.startswith("execute_tool"))
    assert (tool.parent is not None) is tool_parent


@pytest.mark.parametrize("make, sdk_spans", [(cli.make_client, 0), (anthropic.Anthropic, 1)])
def test_sdk_own_spans_are_off(global_spans, make, sdk_spans):
    """The control (default client) shows the duplicate leaf the CLI client must not emit."""
    body = text_msg().model_dump(mode="json")
    http = httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json=body)))
    client = make(api_key="test-key", http_client=http)
    client.messages.create(model="claude-haiku-5-5", max_tokens=8, messages=[])
    assert len(global_spans.get_finished_spans()) == sdk_spans


def test_prior_turns_are_sent_before_the_prompt(tmp_path, spans):
    client = FakeClient(text_msg())
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    agent.answer(
        "and now?",
        "assistant-v1",
        client,
        tmp_path / "u.jsonl",
        producer=spans.producer,
        history=history,
    )
    assert client.calls[0]["messages"] == [*history, {"role": "user", "content": "and now?"}]
