"""Completed subagent turns from the bundled Pi extension's final tool event."""


def subagent_turns(event):
    if event.get("type") != "tool_execution_end" or event.get("toolName") != "subagent":
        return
    payload = event.get("result")
    details = payload.get("details") if isinstance(payload, dict) else None
    results = details.get("results") if isinstance(details, dict) else None
    if not isinstance(results, list):
        return
    for result in results:
        if not isinstance(result, dict) or not isinstance(result.get("messages"), list):
            continue
        for message in result["messages"]:
            if isinstance(message, dict) and message.get("role") == "assistant":
                yield message
