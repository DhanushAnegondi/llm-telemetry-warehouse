import pytest
from pika.exceptions import StreamLostError

from telemetry.rmq import BrokerUnavailable, Stream


class LostConsumer:
    def basic_ack(self, tag, multiple):
        raise StreamLostError("connection reset")


def test_ack_on_a_lost_connection_raises_broker_unavailable():
    stream = Stream.__new__(Stream)
    stream._consumer = LostConsumer()
    with pytest.raises(BrokerUnavailable):
        stream.ack(7)
