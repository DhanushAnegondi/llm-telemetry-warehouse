from traffic.usage import Usage, rebuild_usage
from traffic.wildchat import Message

HELLO = "hello world"


def msg(role: str) -> Message:
    return Message(role=role, content=HELLO)


def test_first_turn_counts_message_overhead_fields_and_priming():
    assert rebuild_usage([msg("user")], HELLO) == Usage(input_tokens=9, output_tokens=2)


def test_second_turn_resends_the_whole_history():
    history = [msg("user"), msg("assistant"), msg("user")]
    assert rebuild_usage(history, HELLO) == Usage(input_tokens=21, output_tokens=2)


def test_special_token_text_counts_as_plain_text():
    history = [Message(role="user", content="<|endoftext|>")]
    assert rebuild_usage(history, "<|endoftext|>").output_tokens == 7
