import json

from evals import Item


def item(n: int, text: str, out: str = "ok") -> Item:
    msgs = [{"role": "user", "parts": [{"type": "text", "content": text}]}]
    reply = [{"role": "assistant", "parts": [{"type": "text", "content": out}]}]
    return Item(
        item_id=f"{n:032x}",
        trace_id=n.to_bytes(16, "big"),
        stratum="assistant|claude-haiku-5-5|turn1|short|plain|ok",
        feature="assistant",
        model="claude-haiku-5-5",
        language="English",
        turn_index=1,
        messages_json=json.dumps(msgs),
        reference_output_json=json.dumps(reply),
    )
