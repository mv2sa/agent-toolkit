"""Offline tests of the Gemini format and the broker that uses it. The settings must name a Gemini model."""

import json
import socket
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate
import gemini_format
import wire

TOOLS = [{"name": name, "description": "", "parametersJsonSchema": {}} for name in sorted(wire.STRUCTURED_TOOLS)]
STOCK = {"name": "opencode_worktree_remove"}
ASK = {"role": "user", "parts": [{"text": "fixture"}]}
CALL = {"functionCall": {"id": "call_1", "name": "read", "args": {"path": "README.md"}}, "thoughtSignature": "opaque"}
RESULT = {"functionResponse": {"id": "call_1", "name": "read", "response": {"name": "read", "content": "fixture"}}}


def request(**changes):
    body = {"contents": [ASK], "generationConfig": gemini_format.GENERATION, "tools": [{"functionDeclarations": TOOLS}],
            "systemInstruction": {"parts": [{"text": "Fixture."}, {"text": wire.OUTPUT_INSTRUCTION}]}, **changes}
    return json.dumps({key: value for key, value in body.items() if value is not None}).encode()


def chunk(*parts, finish=None, **changes):
    usage = {"promptTokenCount": 25, "candidatesTokenCount": 9, "thoughtsTokenCount": 6, "totalTokenCount": 40, "serviceTier": "standard"}
    candidate = {"index": 0, "content": {"role": "model", "parts": list(parts)}}
    if finish:
        candidate["finishReason"] = finish
    return {"candidates": [candidate], "usageMetadata": usage, "modelVersion": wire.SERVED_MODEL, "responseId": "fixture", **changes}


def stream(*chunks):
    return b"".join(b"data: " + json.dumps(item).encode() + b"\r\n\r\n" for item in chunks)


END = chunk({"text": ""}, finish="STOP")


class GeminiFormat(unittest.TestCase):
    def prepare(self, raw):
        return gemini_format.prepare_request(raw, wire.MODEL, allowed=wire.STRUCTURED_TOOLS)

    def test_the_agent_gets_the_editing_tools_of_its_model(self):
        self.assertLessEqual({"edit", "write"}, wire.STRUCTURED_TOOLS)
        self.assertNotIn("patch", wire.STRUCTURED_TOOLS)

    def test_a_conversation_passes_and_only_stock_tools_are_removed(self):
        answer = {"role": "model", "parts": [{"text": "Plan.", "thought": True}, {"text": "Reading.", "thoughtSignature": "opaque"}, CALL]}
        raw = request(contents=[ASK, answer, {"role": "user", "parts": [RESULT]}],
                      tools=[{"functionDeclarations": [*TOOLS, STOCK]}])
        sent = json.loads(self.prepare(raw))
        self.assertEqual(sent, {**json.loads(raw), "tools": [{"functionDeclarations": TOOLS}]})

    def test_anything_that_changes_cost_tools_or_instructions_is_refused(self):
        generation = gemini_format.GENERATION
        said = lambda role, *parts: [ASK, {"role": role, "parts": list(parts)}]
        reason = wire.RequestReason
        for expected, changes in (
            (reason.EFFORT, {"generationConfig": {**generation, "thinkingConfig": {"includeThoughts": True, "thinkingLevel": "none"}}}),
            (reason.EFFORT, {"generationConfig": {"maxOutputTokens": wire.MAX_OUTPUT_TOKENS}}),
            (reason.SETTINGS, {"generationConfig": {**generation, "maxOutputTokens": wire.MAX_OUTPUT_TOKENS + 1}}),
            (reason.SETTINGS, {"generationConfig": {**generation, "candidateCount": 2}}),
            (reason.SETTINGS, {"serviceTier": "priority"}), (reason.SETTINGS, {"cachedContent": "fixture"}),
            (reason.SETTINGS, {"continuationToken": "fixture"}), (reason.SETTINGS, {"contents": None}),
            (reason.TOOLS, {"tools": [{"googleSearch": {}}]}), (reason.TOOLS, {"tools": None}),
            (reason.TOOLS, {"tools": [{"functionDeclarations": TOOLS, "codeExecution": {}}]}),
            (reason.TOOLS, {"tools": [{"functionDeclarations": TOOLS[:-1]}]}),
            (reason.TOOLS, {"tools": [{"functionDeclarations": [*TOOLS, {"name": "shell"}]}]}),
            (reason.TOOLS, {"tools": [{"functionDeclarations": [*TOOLS, TOOLS[0]]}]}),
            (reason.TOOL_CHOICE, {"toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [STOCK["name"]]}}}),
            (reason.TOOL_CHOICE, {"toolConfig": {"retrievalConfig": {}}}),
            (reason.INPUT, {"contents": []}), (reason.INPUT, {"contents": [{"role": "system", "parts": []}]}),
            (reason.MESSAGE, {"contents": said("user", {"inlineData": {"mimeType": "image/png", "data": ""}})}),
            (reason.MESSAGE, {"contents": said("user", {"fileData": {"fileUri": "https://example.org"}})}),
            (reason.MESSAGE, {"contents": said("user", "text")}),
            (reason.TOOL_CALL, {"contents": said("user", CALL)}),
            (reason.TOOL_CALL, {"contents": said("model", {"functionCall": {**CALL["functionCall"], "name": "shell"}})}),
            (reason.TOOL_RESULT, {"contents": said("model", RESULT)}),
            (reason.TOOL_RESULT, {"contents": said("user", {"functionResponse": {**RESULT["functionResponse"], "parts": []}})}),
            (reason.OUTPUT_FORMAT, {"systemInstruction": None}),
            (reason.OUTPUT_FORMAT, {"systemInstruction": {"parts": [{"text": wire.OUTPUT_INSTRUCTION}] * 2}}),
            (reason.OUTPUT_FORMAT, {"systemInstruction": {"parts": []}, "contents": [{"role": "user", "parts": [{"text": wire.OUTPUT_INSTRUCTION}]}]}),
            (reason.MESSAGE, {"systemInstruction": {"parts": [{"fileData": {}}]}}),
        ):
            with self.subTest(expected=expected, changes=str(changes)[:90]):
                ledger, send = Mock(), Mock()
                with self.assertRaises(wire.RequestStop) as raised:
                    gate.guarded_call(request(**changes), wire.MODEL, ledger, send, allowed=wire.STRUCTURED_TOOLS)
                self.assertEqual(raised.exception.reason, expected)
                ledger.reserve.assert_not_called()
                send.assert_not_called()
        with self.assertRaises(wire.RequestStop):
            gemini_format.prepare_request(request(), "another-model", allowed=wire.STRUCTURED_TOOLS)

    def test_what_was_said_and_called_keeps_its_exact_text_and_order(self):
        second = {"functionCall": {"id": "call_2", "name": "readiness_state"}}
        raw = stream(chunk({"text": "Plan.", "thought": True}), chunk({"text": "I will "}), chunk({"text": "read.\n"}), chunk({"text": ""}),
                     chunk(CALL, second), chunk({"text": "\n"}), chunk({"text": "Hm.", "thought": True}), chunk({"text": "Done."}), END)
        self.assertEqual(gemini_format.attest_stream(raw), ("fixture", {"input_tokens": 25, "output_tokens": 15}))
        self.assertEqual(list(gemini_format.announced(raw)), [
            ("public", "I will read.\n"), ("tool", "read", {"path": "README.md"}, "call_1"), ("tool", "readiness_state", {}, "call_2"),
            ("public", "\n"), ("public", "Done.")])

    def test_recorded_replies_from_each_provider_are_read_as_they_were_sent(self):
        replies = [reply for reply in json.loads(Path(__file__).with_name("recorded_replies.json").read_bytes())["replies"]
                   if "modelVersion" in reply["events"][0]]
        self.assertEqual({reply["provider"] for reply in replies}, {"google", "opencode"})
        for reply in replies:
            raw = stream(*reply["events"])
            with self.subTest(recording=reply["recording"]), patch.object(gemini_format, "SERVED_MODEL", reply["model"]):
                _, usage = gemini_format.attest_stream(raw)
                self.assertEqual(list(map(list, gemini_format.announced(raw))), reply["announced"])
                self.assertEqual("reported_usd" in usage, reply["provider"] == "opencode")

    def test_only_a_complete_reply_from_the_configured_model_counts(self):
        usage = chunk()["usageMetadata"]
        reason = wire.ResponseReason
        error = lambda status: stream({"error": {"code": 0, "status": status, "message": "private words"}})
        for expected, raw in (
            (reason.START, stream(chunk(modelVersion="another-model"), END)), (reason.START, stream(chunk(modelVersion=None), END)),
            (reason.START, stream(chunk(responseId=""), END)),
            (reason.IDENTITY, stream(chunk(), {**END, "responseId": "other"})),
            (reason.IDENTITY, stream(chunk(), {**END, "modelVersion": "another-model"})),
            (reason.NO_COMPLETION, stream(chunk({"text": "Cut"}))), (reason.PROGRESS, stream(END, chunk({"text": "More."}))),
            (reason.CARDINALITY, stream({**END, "candidates": END["candidates"] * 2})),
            (reason.EVENT_INDEX, stream({**END, "candidates": [{**END["candidates"][0], "index": 1}]})),
            (reason.OUTPUT_LIMIT, stream(chunk(finish="MAX_TOKENS"))), (reason.CONTENT_FILTER, stream(chunk(finish="SAFETY"))),
            (reason.CONTENT_FILTER, stream(chunk(promptFeedback={"blockReason": "OTHER"}))),
            (reason.CONTENT_FILTER, stream(chunk(promptFeedback="private words"))),
            (reason.MALFORMED_CALL, stream(chunk(finish="MALFORMED_FUNCTION_CALL"))), (reason.INCOMPLETE, stream(chunk(finish="CONTINUATION"))),
            (reason.INCOMPLETE, stream(chunk(finish=["STOP"]))),
            (reason.TOOL_CALL, stream(chunk({"functionCall": {"name": "read", "args": {}}}), END)),
            *((reason.TOOL_CALL, stream(chunk({"functionCall": {"id": "x", "name": "read", "args": args}}), END)) for args in ([], None, "{}")),
            (reason.DETAIL_DUPLICATE, stream(chunk(CALL), chunk(CALL), END)),
            (reason.ITEM_PARTS, stream(chunk({"inlineData": {}}), END)), (reason.ITEM_PARTS, stream(chunk({"executableCode": {}}), END)),
            (reason.ITEM_PARTS, stream(chunk({"text": 1}), END)), (reason.ITEM_PARTS, stream(chunk("text"), END)),
            (reason.FAILED_THROTTLED, error("RESOURCE_EXHAUSTED")), (reason.FAILED_SERVER, error("UNAVAILABLE")),
            (reason.ERROR_EVENT, error("private words")), (reason.ERROR_EVENT, stream({"error": "private words"})),
            (reason.EFFORT_OR_USAGE, stream({**END, "usageMetadata": None})),
            (reason.EFFORT_OR_USAGE, stream(chunk({"text": "Early counts."}), {**END, "usageMetadata": None})), (reason.ENVELOPE, stream({**END, "usageMetadata": {**usage, "serviceTier": "priority"}})),
            *((reason.USAGE, stream({**END, "usageMetadata": {**usage, **change}})) for change in (
                {"totalTokenCount": 41}, {"promptTokenCount": 25.0}, {"promptTokenCount": 0, "totalTokenCount": 15}, {"cost": "0.1"}, {"cost": -1},
                {"thoughtsTokenCount": wire.MAX_OUTPUT_TOKENS, "totalTokenCount": 34 + wire.MAX_OUTPUT_TOKENS})),
            (reason.SSE_SEQUENCE, b"event: fixture\n" + stream(END)), (reason.SSE_JSON, b"data: {\n\n"), (reason.SSE_FRAMING, stream(END)[:-2]),
        ):
            with self.subTest(expected=expected, raw=raw[:160]), tempfile.TemporaryDirectory() as scratch:
                with self.assertRaises(wire.ResponseStop) as raised:
                    gemini_format.attest_stream(raw)
                self.assertEqual(raised.exception.reason, expected)
                ledger = gate.Ledger(Path(scratch) / "ledger", gate.MOST_APPROVABLE)
                ledger.start_slot()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), wire.MODEL, ledger, lambda _body: raw, allowed=wire.STRUCTURED_TOOLS)
                self.assertEqual((ledger.stop_reason, ledger.cost), (expected.value, ledger.reserved))
                self.assertNotIn("private", "".join(path.read_text() for path in ledger.claims.iterdir()))

    def test_empty_optional_fields_and_a_closing_usage_chunk_are_normal(self):
        usage = {**chunk()["usageMetadata"], "cachedContentTokenCount": None, "toolUsePromptTokenCount": None}
        ending = {"candidates": [{"index": 0, "finishReason": "STOP", "content": None}], "usageMetadata": None, "modelVersion": wire.SERVED_MODEL, "responseId": "fixture"}
        closing = {"usageMetadata": usage, "modelVersion": wire.SERVED_MODEL, "responseId": "fixture"}
        raw = stream(chunk({"text": "Hi.", "thought": None}), ending, closing)
        self.assertEqual(gemini_format.attest_stream(raw)[1], {"input_tokens": 25, "output_tokens": 15})
        self.assertEqual(list(gemini_format.announced(raw)), [("public", "Hi.")])

    def test_a_reported_cost_counts_wherever_it_appears_and_even_when_the_reply_is_refused(self):
        usage = chunk()["usageMetadata"]
        paid = lambda cost, finish: chunk({"text": "Hi."}, finish=finish, usageMetadata={**usage, "cost": cost})
        closing = {"usageMetadata": usage, "modelVersion": wire.SERVED_MODEL, "responseId": "fixture"}
        small = gate.quote(25, 15) + Decimal("0.001")
        for raw, counted, stop in (
            (stream(paid(float(small), "STOP"), closing), small, "price_above_list"),
            (stream(paid(9, "STOP"), closing), Decimal(9), "charge_above_reservation"),
            (stream(paid(float(small), "STOP"), closing).replace(b', "modelVersion"', b',\r\ndata: "modelVersion"'), small, "price_above_list"),
            (stream(paid(9, "MAX_TOKENS")).replace(b', "modelVersion"', b',\r\ndata: "modelVersion"'), Decimal(9), "charge_above_reservation"),
            (stream(chunk({"text": "Hi."}), paid(9, "STOP")).replace(b', "', b',\r\ndata: "').replace(b"\r\n\r\n", b"\r\n"), Decimal(9), "charge_above_reservation"),
            (stream(chunk({"text": "Hi."}), paid(float(small), "STOP")).replace(b', "', b',\r\ndata: "').replace(b"\r\n\r\n", b"\r\n"), None, "price_above_list"),
            (stream(paid(float(small), "MAX_TOKENS")), None, "price_above_list"), (stream(paid(9, "SAFETY")), Decimal(9), "charge_above_reservation"),
            (stream(paid(9, None)), Decimal(9), "charge_above_reservation"), (stream(paid(9, "STOP"))[:-2], Decimal(9), "charge_above_reservation"),
        ):
            with self.subTest(stop=stop, raw=raw[:200]), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", gate.MOST_APPROVABLE)
                ledger.start_slot()
                with self.assertRaises(ValueError):
                    gate.guarded_call(request(), wire.MODEL, ledger, lambda _body: raw, allowed=wire.STRUCTURED_TOOLS)
                self.assertEqual((ledger.stop_reason, ledger.cost), (stop, counted or ledger.reserved))
                self.assertTrue(json.loads((ledger.claims / "1.1.status").read_bytes())["above_list"])

    def test_what_the_model_writes_never_passes_for_a_cost(self):
        fake = {"usageMetadata": {"promptTokenCount": 9_000_000, "cost": 9}}
        call = {"functionCall": {"id": "call_1", "name": "read", "args": {"path": fake}}}
        line = json.dumps(fake).encode()
        reply = stream(chunk(call), END).replace(line, b"\r\ndata: " + line + b"\r\ndata: ")
        self.assertEqual(reply.count(b"data: " + line + b"\r\n"), 1)
        for raw, accepted in ((reply, True), (reply.replace(b'"STOP"', b'"SAFETY"'), False), (reply.replace(b'"candidates"', b"broken", 1), False),
                              (reply[:reply.index(line) + len(line)], False)):
            with self.subTest(accepted=accepted, raw=raw[:80]), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", gate.MOST_APPROVABLE)
                ledger.start_slot()
                call = lambda: gate.guarded_call(request(), wire.MODEL, ledger, lambda _body: raw, allowed=wire.STRUCTURED_TOOLS)
                if accepted:
                    self.assertEqual(call(), raw)
                else:
                    self.assertRaises(ValueError, call)
                self.assertEqual(ledger.cost, gate.quote(25, 15) if accepted else ledger.reserved)
                self.assertNotIn("above_list", json.loads((ledger.claims / "1.1.status").read_bytes()))

    def test_the_broker_accepts_only_the_address_of_the_configured_model(self):
        other = gemini_format.PATH.replace(wire.MODEL, "another-model")
        for path, status, stop in ((gemini_format.PATH, b" 200 ", None), (other, b" 400 ", "broker_request_shape"),
                                   (gemini_format.PATH.replace("?alt=sse", ""), b" 400 ", "broker_request_shape")):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", gate.MOST_APPROVABLE)
                ledger.start_slot()
                address, body = Path(scratch) / "broker", request()
                with gate.UnixBroker(address, wire.MODEL, ledger, lambda _body: stream(END), allowed=wire.STRUCTURED_TOOLS) as broker:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.settimeout(2)
                        client.connect(str(address))
                        client.sendall(f"POST {path} HTTP/1.1\r\nHost: fixture\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
                        client.shutdown(socket.SHUT_WR)
                        broker.handle_request()
                        reply = client.makefile("rb").read()
                self.assertIn(status, reply.split(b"\r\n", 1)[0])
                self.assertEqual(ledger.stop_reason, stop)
                self.assertEqual(ledger.cost, gate.quote(25, 15) if stop is None else Decimal(0))


if __name__ == "__main__":
    unittest.main()
