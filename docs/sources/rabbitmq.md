# Source cards: RabbitMQ 4.x streams over AMQP 0.9.1 and pika (M0.2b)
Fetched 2026-12-14. Docs version shown on rabbitmq.com/docs/streams: 4.4. Quotes checked against the page markdown source
(github.com/rabbitmq/rabbitmq-website `docs/streams.md`, the source of rabbitmq.com/docs/streams) unless noted.
pika cards (pika-1..4) are carried from the data-contract-gate cards fetched the same day and were not re-fetched in this run.

### rmq-1 declare a stream
claim: A stream is declared over AMQP 0.9.1 by setting the queue argument x-queue-type to stream.
url: https://www.rabbitmq.com/docs/streams#declaring
version: 4.4
fetched: 2026-12-14
quote: "To declare a stream, set the `x-queue-type` queue argument to `stream`"

### rmq-2 retention arguments
claim: Retention is bounded by x-max-length-bytes and x-max-age (neither has a default); x-max-age takes a unit string.
url: https://www.rabbitmq.com/docs/streams#retention
version: 4.4
fetched: 2026-12-14
quote: "Sets the maximum size of the stream in bytes." / "Sets the maximum age of the stream."
quote2: "valid units: Y, M, D, h, m, s" / "e.g. `7D` for a week"

### rmq-3 consuming needs QoS prefetch and acks
claim: A stream consumer must set per-consumer QoS prefetch (basic.qos) and acknowledge deliveries; global QoS is rejected.
url: https://www.rabbitmq.com/docs/streams#global-qos
version: 4.4
fetched: 2026-12-14
quote: "consumption requires QoS prefetch to be set. The acks works as a credit mechanism to advance the current offset of the consumer."
quote2: "Streams do not support global QoS prefetch where a channel sets a single prefetch limit for all consumers using that channel." (page text; the source markdown wraps "QoS prefetch" in a link)
note: The page does not write "basic.qos"; its Java sample comments say "QoS must be specified" and "ack is required".

### rmq-4 x-stream-offset consumer argument
claim: x-stream-offset (consumer argument on basic.consume) takes first, last, next, a numeric offset, a timestamp or an interval string; unspecified means next.
url: https://www.rabbitmq.com/docs/streams#consuming
version: 4.4
fetched: 2026-12-14
quote: "`first` - start from the first available message in the log" / "`next` - same as not specifying any offset" / "Offset - a numerical value specifying an exact offset to attach to the log at."
quote2: "With AMQP 0.9.1, the timestamp used is POSIX time with an accuracy of one second, that is the number of seconds since 00:00:00 UTC, 1970-01-01."
note: Interval uses "the same specification as `x-max-age`".

### rmq-5 non-destructive reads
claim: Acks do not remove stream messages; the log is read repeatedly until retention expires it.
url: https://www.rabbitmq.com/docs/streams
version: 4.4
fetched: 2026-12-14
quote: "Streams model an append-only log of messages that can be repeatedly read until they expire."

### rmq-6 publisher confirms on streams
claim: Streams support publisher confirms; a confirm is issued after replication to a quorum of replicas.
url: https://www.rabbitmq.com/docs/streams#data-safety
version: 4.4
fetched: 2026-12-14
quote: "publisher confirms are only issued once the data has been replicated to a quorum of stream replicas."

### rmq-7 stream is an AMQP 0.9.1 queue; default exchange routing
claim: A stream is still an AMQP 0.9.1 queue, and the default exchange routes a message whose routing key equals a queue name to that queue, so publishing with exchange "" and routing_key = stream name reaches the stream. The two pages are never joined in the docs: no page says "default exchange" together with "stream".
url: https://www.rabbitmq.com/tutorials/amqp-concepts#exchange-default
version: current page (docs 4.4 for streams)
fetched: 2026-12-14
quote: "a message published to the default exchange with the routing key "search-indexing-online" will be routed to the queue "search-indexing-online"."
quote2: "A stream remains an AMQP 0.9.1 queue, so it can be bound to any exchange after its creation" (https://www.rabbitmq.com/docs/streams)
note: Inference from two quotes; confirm with one real publish in the build. A publisher with pika also needs confirm_delivery (pika-2).

### rmq-8 Docker image tag
claim: rabbitmq:4.4.1-management exists on Docker Hub and is the newest non-alpine 4.x management tag (also 4.4.1-management-alpine, 4.4-management). The docs name the image community-maintained.
url: https://hub.docker.com/_/rabbitmq/tags?name=4.4
version: 4.4.1 (docs: latest release 4.4.1, rabbitmq.com/docs/download)
fetched: 2026-12-14
quote: "docker run -it --rm --name rabbitmq -p 5672:5672 -p 15672:15672 rabbitmq:4-management" (https://www.rabbitmq.com/docs/download)
note: Tag existence read from the Docker Hub API (hub.docker.com/v2/repositories/library/rabbitmq/tags/?name=4.4.1-management): results 4.4.1-management-alpine and 4.4.1-management. Image tag rabbitmq:4.4.1-management is still current as of the fetch date.

### rmq-9 UNSUPPORTED: delivered message carries its offset in an `x-stream-offset` header
UNSUPPORTED: pages checked: rabbitmq.com/docs/streams (raw markdown: every `x-stream-offset` hit, lines 187-245, is the consumer argument), plus, in the earlier run, /docs/consumers, /docs/confirms, /docs/consumer-prefetch, /docs/stream-core-plugin-comparison. None says a delivered message has an `x-stream-offset` header. unverified: verify with a real run before the design relies on it.

## pika (version in pika/__init__.py on main: 1.5.1; docs pika.github.io/pika/latest)
### pika-1 channel()
claim: BlockingConnection.channel() creates a BlockingChannel.
url: https://pika.github.io/pika/latest/modules/adapters/blocking/
version: pika 1.5.1 (main)
fetched: 2026-12-14 (carried)
quote: "Create a new channel with the next available channel number or pass in a channel number to use."

### pika-2 confirm_delivery
claim: confirm_delivery() turns on publisher confirms; basic_publish then raises UnroutableError or NackError.
url: https://pika.github.io/pika/latest/modules/adapters/blocking/
version: pika 1.5.1 (main)
fetched: 2026-12-14 (carried)
quote: "Turn on RabbitMQ-proprietary Confirm mode in the channel."
quote2: "raised when a message published in publisher-acknowledgements mode is Nack'ed by the broker."

### pika-3 basic_consume arguments, basic_qos, publish properties
claim: basic_consume(..., arguments=None) passes consumer arguments (x-stream-offset); basic_qos(prefetch_size=0, prefetch_count=0, global_qos=False); basic_publish takes properties (headers go in BasicProperties.headers).
url: https://pika.github.io/pika/latest/modules/adapters/blocking/
version: pika 1.5.1 (main)
fetched: 2026-12-14 (carried)
quote: ":param arguments: Custom key/value pair arguments for the consumer"
quote2: ":param properties: message properties"

### pika-4 thread safety
claim: BlockingConnection is deprecated (removal in 2.0) and not thread-safe except add_callback_threadsafe.
url: https://pika.github.io/pika/latest/modules/adapters/blocking/
version: pika 1.5.1 (main)
fetched: 2026-12-14 (carried)
quote: "NOTE: This is the only thread-safe method in `BlockingConnection`. All other manipulations of `BlockingConnection` must be performed from the connection's thread."
quote2: "BlockingConnection is deprecated and will be removed in Pika 2.0."
