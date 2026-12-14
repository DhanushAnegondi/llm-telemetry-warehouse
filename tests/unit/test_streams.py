import pytest
from pika.exceptions import ChannelClosedByBroker

from telemetry import streams

URL = "amqp://u:p@localhost:5672/%2F"
WANT = (
    True,
    {"x-queue-type": "stream", "x-max-age": "7D", "x-max-length-bytes": 20_000_000_000},
)


class FakeChannel:
    def __init__(self, queues):
        self.queues = queues

    def queue_declare(self, name, durable, arguments):
        have = self.queues.setdefault(name, (durable, arguments))
        if have != (durable, arguments):
            raise ChannelClosedByBroker(406, "PRECONDITION_FAILED")


class FakeConnection:
    def __init__(self, queues):
        self.queues = queues

    def channel(self):
        return FakeChannel(self.queues)

    def close(self):
        pass


@pytest.fixture
def broker(monkeypatch):
    queues = {}
    monkeypatch.setattr(streams.pika, "BlockingConnection", lambda params: FakeConnection(queues))
    monkeypatch.setenv("RABBITMQ_URL", URL)
    return queues


def test_declares_otlp_spans_as_durable_stream_with_seven_day_20gb_retention(broker):
    assert streams.main() == 0
    assert broker == {"otlp_spans": WANT}


def test_second_declare_exits_zero_and_leaves_the_stream_unchanged(broker):
    assert streams.main() == 0
    assert streams.main() == 0
    assert broker == {"otlp_spans": WANT}


def test_declare_against_a_stream_with_other_retention_exits_one(broker):
    broker["otlp_spans"] = (True, {"x-queue-type": "stream", "x-max-age": "1D"})
    assert streams.main() == 1
