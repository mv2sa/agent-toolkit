"""Check Gemini requests and streamed replies."""

import json

from wire import (EFFORT, MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS, MAX_REQUEST_BYTES, MODEL, OUTPUT_INSTRUCTION, SERVED_MODEL,
                  RequestReason, RequestStop, ResponseReason, ResponseStop, billed, check_tool_names, exact_json, offered_tools,
                  reject_constant, reported_cost, sse_frames, token_count, unique_keys, unpack)


ENDPOINT = f"/models/{MODEL}:streamGenerateContent?alt=sse"
PATH = "/v1beta" + ENDPOINT
GENERATION = {"maxOutputTokens": MAX_OUTPUT_TOKENS, "thinkingConfig": {"includeThoughts": True, "thinkingLevel": EFFORT}}
CLIENT = {
    "package": "@opencode/ai/providers/google",
    "settings": {"baseURL": "http://127.0.0.1:18080/v1beta"},
    "body": {"generationConfig": GENERATION},
}
ERRORS = {
    "RESOURCE_EXHAUSTED": ResponseReason.FAILED_THROTTLED, "UNAVAILABLE": ResponseReason.FAILED_SERVER,
    "INTERNAL": ResponseReason.FAILED_SERVER, "DEADLINE_EXCEEDED": ResponseReason.FAILED_SERVER,
    "INVALID_ARGUMENT": ResponseReason.FAILED_REQUEST, "PERMISSION_DENIED": ResponseReason.FAILED_FORBIDDEN,
}
FINISHES = {
    "MAX_TOKENS": ResponseReason.OUTPUT_LIMIT,
    **dict.fromkeys(("SAFETY", "RECITATION", "LANGUAGE", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"), ResponseReason.CONTENT_FILTER),
    **dict.fromkeys(("MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL", "TOO_MANY_TOOL_CALLS", "MALFORMED_RESPONSE"),
                    ResponseReason.MALFORMED_CALL),
}


def first_request(text):
    """The small request that checks a provider before the study's own."""
    return {"contents": [{"role": "user", "parts": [{"text": text}]}], "generationConfig": GENERATION}


def fields(value, required, optional=()):
    return type(value) is dict and set(required) <= set(value) <= {*required, *optional}


def text_only(part):
    return fields(part, {"text"}) and type(part["text"]) is str


def signed(part):
    return type(part.get("thoughtSignature", "")) is str


def check_part(part, role, allowed):
    """Text, the model's calls and their results. Anything else, such as an image or a file, is refused."""
    if type(part) is not dict:
        raise RequestStop(RequestReason.MESSAGE)
    if "functionCall" in part:
        call = part["functionCall"]
        if (role != "model" or not fields(part, {"functionCall"}, {"thoughtSignature"}) or not signed(part)
                or not fields(call, {"id", "name", "args"}) or type(call["id"]) is not str or type(call["name"]) is not str
                or type(call["args"]) is not dict or (allowed is not None and call["name"] not in allowed)):
            raise RequestStop(RequestReason.TOOL_CALL)
    elif "functionResponse" in part:
        result = part["functionResponse"]
        if (role != "user" or not fields(part, {"functionResponse"}) or not fields(result, {"id", "name", "response"})
                or type(result["id"]) is not str or type(result["name"]) is not str
                or not fields(result["response"], {"name", "content"})
                or any(type(value) is not str for value in result["response"].values())):
            raise RequestStop(RequestReason.TOOL_RESULT)
    elif role == "user":
        if not text_only(part):
            raise RequestStop(RequestReason.MESSAGE)
    elif (not fields(part, {"text"}, {"thought", "thoughtSignature"}) or type(part["text"]) is not str
          or type(part.get("thought", False)) is not bool or not signed(part)):
        raise RequestStop(RequestReason.REASONING if part.get("thought") else RequestReason.MESSAGE)


def prepare_request(raw, alias, *, allowed=None):
    if not 0 < len(raw) <= MAX_REQUEST_BYTES:
        raise RequestStop(RequestReason.BODY_SIZE)
    # The address names the model, and the broker accepts only that one address.
    if alias != MODEL:
        raise RequestStop(RequestReason.ALIAS)
    try:
        data = unpack(raw)
    except (ValueError, RecursionError):
        raise RequestStop(RequestReason.JSON) from None
    # Nothing here can ask for another service tier, a stored cache, more candidates or a continued reply.
    if not fields(data, {"contents", "generationConfig"}, {"systemInstruction", "tools", "toolConfig"}):
        raise RequestStop(RequestReason.SETTINGS)
    generation = data["generationConfig"]
    if type(generation) is not dict or not exact_json(generation.get("thinkingConfig"), GENERATION["thinkingConfig"]):
        raise RequestStop(RequestReason.EFFORT)
    if not exact_json(generation, GENERATION):
        raise RequestStop(RequestReason.SETTINGS)
    tools = data.get("tools", [])
    if (type(tools) is not list or len(tools) > 1 or any(
            not fields(tool, {"functionDeclarations"}) or type(tool["functionDeclarations"]) is not list for tool in tools)):
        raise RequestStop(RequestReason.TOOLS)
    declared = tools[0]["functionDeclarations"] if tools else []
    if any(type(tool) is not dict or type(tool.get("name")) is not str for tool in declared):
        raise RequestStop(RequestReason.TOOLS)
    names = [tool["name"] for tool in declared]
    check_tool_names(names, allowed)
    if "toolConfig" in data:
        choice = data["toolConfig"].get("functionCallingConfig") if fields(data["toolConfig"], {"functionCallingConfig"}) else None
        only = choice.get("allowedFunctionNames", []) if fields(choice, {"mode"}, {"allowedFunctionNames"}) else None
        if (only is None or choice["mode"] not in ("AUTO", "NONE", "ANY") or type(only) is not list
                or any(type(name) is not str or name not in (names if allowed is None else allowed) for name in only)):
            raise RequestStop(RequestReason.TOOL_CHOICE)
    contents = data["contents"]
    if type(contents) is not list or not contents:
        raise RequestStop(RequestReason.INPUT)
    for content in contents:
        if (not fields(content, {"role", "parts"}) or content["role"] not in ("user", "model")
                or type(content["parts"]) is not list):
            raise RequestStop(RequestReason.INPUT)
        for part in content["parts"]:
            check_part(part, content["role"], allowed)
    system = data.get("systemInstruction", {"parts": []})
    if not fields(system, {"parts"}) or type(system["parts"]) is not list or not all(map(text_only, system["parts"])):
        raise RequestStop(RequestReason.MESSAGE)
    if allowed is not None and sum(part["text"].count(OUTPUT_INSTRUCTION) for part in system["parts"]) != 1:
        raise RequestStop(RequestReason.OUTPUT_FORMAT)
    try:
        data = json.loads(raw, object_pairs_hook=unique_keys, parse_constant=reject_constant)
        if tools:
            data["tools"][0]["functionDeclarations"] = offered_tools(data["tools"][0]["functionDeclarations"], allowed)
        body = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
    except (ValueError, RecursionError):
        raise RequestStop(RequestReason.ENCODING) from None
    if len(body) > MAX_REQUEST_BYTES:
        raise RequestStop(RequestReason.ENCODED_SIZE)
    return body


def stream_chunks(raw):
    for labels, data in sse_frames(raw):
        try:
            chunk = unpack(data)
        except ValueError:
            raise ResponseStop(ResponseReason.SSE_JSON) from None
        if labels or type(chunk) is not dict:
            raise ResponseStop(ResponseReason.SSE_SEQUENCE)
        yield chunk


def present(value):
    """Gemini may send an optional field as null."""
    return {key: item for key, item in value.items() if item is not None} if type(value) is dict else value


def reply_parts(candidate):
    """The parts of one chunk, as text, thoughts and calls."""
    content = present(candidate.get("content", {}))
    if not fields(content, (), {"role", "parts"}) or content.get("role", "model") != "model" or type(content.get("parts", [])) is not list:
        raise ResponseStop(ResponseReason.ITEM_PARTS)
    for part in content.get("parts", []):
        part = present(part)
        if type(part) is not dict or not signed(part):
            raise ResponseStop(ResponseReason.ITEM_PARTS)
        if "functionCall" in part:
            call = present(part["functionCall"])
            # Without an ID the agent program makes one up, and nothing could prove which call it ran.
            # It passes on null arguments as null, and reads only missing ones as empty.
            if (not fields(part, {"functionCall"}, {"thoughtSignature"}) or not fields(call, {"id", "name"}, {"args"})
                    or type(call["id"]) is not str or not call["id"] or type(call["name"]) is not str
                    or type(part["functionCall"].get("args", {})) is not dict):
                raise ResponseStop(ResponseReason.TOOL_CALL)
            yield "tool", call["name"], call.get("args", {}), call["id"]
        elif fields(part, {"text"}, {"thought", "thoughtSignature"}):
            if type(part["text"]) is not str or type(part.get("thought", False)) is not bool:
                raise ResponseStop(ResponseReason.ITEM_PARTS)
            yield "thought" if part.get("thought") else "public", part["text"]
        elif not fields(part, {"thoughtSignature"}):
            raise ResponseStop(ResponseReason.ITEM_PARTS)


def counts(usage):
    """Tokens received and written, and the cost if the provider reports one. Thoughts are billed as output."""
    return {"input_tokens": token_count(usage, "promptTokenCount") + token_count(usage, "toolUsePromptTokenCount"),
            "output_tokens": token_count(usage, "candidatesTokenCount") + token_count(usage, "thoughtsTokenCount"), **reported_cost(usage)}


def paid(raw):
    """What a reply cost, whether or not it is accepted."""
    return billed(raw, lambda chunk: counts(present(chunk["usageMetadata"])))


def attest_stream(raw):
    """Gemini never repeats the effort it used. The request is checked for it instead."""
    response_id, usage, finished, calls = None, None, False, set()
    for chunk in stream_chunks(raw):
        if "error" in chunk:
            error = chunk["error"]
            status = error.get("status") if type(error) is dict else None
            raise ResponseStop(ERRORS.get(status, ResponseReason.ERROR_EVENT) if type(status) is str else ResponseReason.ERROR_EVENT)
        name = chunk.get("responseId")
        if type(name) is not str or not name or chunk.get("modelVersion") != SERVED_MODEL or response_id not in (None, name):
            raise ResponseStop(ResponseReason.START if response_id is None else ResponseReason.IDENTITY)
        response_id = name
        feedback = chunk.get("promptFeedback")
        if feedback is not None and (type(feedback) is not dict or feedback.get("blockReason")):
            raise ResponseStop(ResponseReason.CONTENT_FILTER)
        candidates = chunk.get("candidates") or []
        # Counts sent before more output are too low, so only those of the last output or after it are used.
        usage = present(chunk.get("usageMetadata")) or (None if candidates else usage)
        if type(candidates) is not list or len(candidates) > 1 or (finished and candidates):
            raise ResponseStop(ResponseReason.PROGRESS if finished else ResponseReason.CARDINALITY)
        for candidate in map(present, candidates):
            if type(candidate) is not dict or type(candidate.get("index", 0)) is not int or candidate.get("index", 0) != 0:
                raise ResponseStop(ResponseReason.EVENT_INDEX)
            for kind, *detail in reply_parts(candidate):
                if kind == "tool":
                    if detail[2] in calls:
                        raise ResponseStop(ResponseReason.DETAIL_DUPLICATE)
                    calls.add(detail[2])
            reason = candidate.get("finishReason")
            if reason not in (None, "FINISH_REASON_UNSPECIFIED", "STOP"):
                raise ResponseStop(FINISHES.get(reason, ResponseReason.INCOMPLETE) if type(reason) is str else ResponseReason.INCOMPLETE)
            finished = reason == "STOP"
    if not finished:
        raise ResponseStop(ResponseReason.NO_COMPLETION)
    if type(usage) is not dict:
        raise ResponseStop(ResponseReason.EFFORT_OR_USAGE)
    if usage.get("serviceTier", "standard") != "standard":
        raise ResponseStop(ResponseReason.ENVELOPE)
    checked = counts(usage)
    received, written = checked["input_tokens"], checked["output_tokens"]
    if (not 0 < received <= MAX_INPUT_TOKENS or not 0 < written <= MAX_OUTPUT_TOKENS
            or token_count(usage, "totalTokenCount") != received + written):
        raise ResponseStop(ResponseReason.USAGE)
    # The last chunk may leave out a cost that an earlier one reported.
    cost = paid(raw).get("reported_usd")
    return response_id, {**checked, **({"reported_usd": cost} if cost else {})}


def announced(raw):
    """What the model said and called, in order. Text runs on across chunks until a thought or a call."""
    said = ""
    for labels, data in sse_frames(raw):
        for candidate in json.loads(data, object_pairs_hook=unique_keys, parse_constant=reject_constant).get("candidates") or []:
            for item in reply_parts(present(candidate)):
                if item[0] == "public":
                    said += item[1]
                elif item[0] == "tool" or item[1]:
                    if said:
                        yield "public", said
                    said = ""
                    if item[0] == "tool":
                        yield item
    if said:
        yield "public", said
