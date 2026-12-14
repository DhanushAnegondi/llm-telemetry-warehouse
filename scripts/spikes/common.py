import atexit
import contextlib
import os
import sys
from pathlib import Path

import pika
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import (
    AnyValue,
    ArrayValue,
    KeyValue,
    KeyValueList,
)
from opentelemetry.proto.resource.v1.resource_pb2 import Resource
from opentelemetry.proto.trace.v1.trace_pb2 import ResourceSpans, ScopeSpans, Span

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.drills.devenv import AMQP  # noqa: E402
from scripts.drills.scratch_stream import (  # noqa: E402
    collector_up,
    scratch_collector,
    scratch_stream,
    stream_name,
)

RMQ_URL = os.environ.get("SPIKE_RMQ_URL") or AMQP
STREAM = stream_name("spike")
_stack = contextlib.ExitStack()
_endpoint = []
atexit.register(_stack.close)


def endpoint():
    if not _endpoint:
        _stack.enter_context(scratch_stream(STREAM))
        _endpoint.append(_stack.enter_context(scratch_collector(STREAM)))
    return _endpoint[0]


def any_value(v):
    if isinstance(v, bool):
        return AnyValue(bool_value=v)
    if isinstance(v, int):
        return AnyValue(int_value=v)
    if isinstance(v, float):
        return AnyValue(double_value=v)
    if isinstance(v, str):
        return AnyValue(string_value=v)
    if isinstance(v, list):
        return AnyValue(array_value=ArrayValue(values=[any_value(x) for x in v]))
    if isinstance(v, dict):
        return AnyValue(kvlist_value=KeyValueList(values=key_values(v)))
    raise TypeError(type(v))


def key_values(d):
    return [KeyValue(key=k, value=any_value(v)) for k, v in d.items()]


def make_span(trace_id, span_id, name, attrs, ts_ns=0, parent=b"", kind=Span.SPAN_KIND_CLIENT):
    return Span(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent,
        name=name,
        kind=kind,
        start_time_unix_nano=ts_ns,
        end_time_unix_nano=ts_ns,
        attributes=key_values(attrs),
    )


def request(spans, service="spike"):
    resource = Resource(attributes=key_values({"service.name": service}))
    return ExportTraceServiceRequest(
        resource_spans=[ResourceSpans(resource=resource, scope_spans=[ScopeSpans(spans=spans)])]
    )


def spans_of(body):
    req = ExportTraceServiceRequest.FromString(body)
    return [s for rs in req.resource_spans for ss in rs.scope_spans for s in ss.spans]


def post(req, timeout=30):
    try:
        return collector_up(endpoint(), req.SerializeToString(), timeout)
    except OSError as e:
        return type(e).__name__


def read_stream(queue=STREAM, since=None, idle=3.0):
    endpoint()
    conn = pika.BlockingConnection(pika.URLParameters(RMQ_URL))
    ch = conn.channel()
    ch.basic_qos(prefetch_count=20)
    offset = "first" if since is None else since
    out = []
    for method, props, body in ch.consume(
        queue, arguments={"x-stream-offset": offset}, inactivity_timeout=idle
    ):
        if method is None:
            break
        out.append((props.headers, body))
        ch.basic_ack(method.delivery_tag)
    conn.close()
    return out
