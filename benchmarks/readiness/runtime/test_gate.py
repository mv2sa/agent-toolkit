"""Offline tests of the request broker."""

import copy
import io
import json
import socket
import sys
import tempfile
import unittest
from decimal import Decimal
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError


sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate
import responses_format
import settings
import wire
from providers import request_additions

BUDGET = gate.MOST_APPROVABLE  # Enough for these requests at any price, whatever limit the study has.
OTHER_EFFORT = "low" if wire.EFFORT != "low" else "medium"


def encode(value):
    return json.dumps(value).encode()


def request(text="fixture", **overrides):
    return encode({
        "model": wire.MODEL, "stream": True, "store": False, "max_output_tokens": wire.MAX_OUTPUT_TOKENS,
        "reasoning": {"effort": wire.EFFORT}, "input": [{"role": "user", "content": text}],
        "tools": [], **overrides,
    })


def frame(kind, sequence, **fields):
    event = {"type": kind, "sequence_number": sequence, **fields}
    return f"event: {kind}\ndata: ".encode() + encode(event) + b"\n\n"


def completion(response_id="resp_fixture", *, detail=(), output=(), **overrides):
    session = {"id": response_id, "model": wire.SERVED_MODEL, "output": []}
    response = {
        **session, "status": "completed", "reasoning": {"effort": wire.EFFORT}, "output": list(output),
        "usage": {"input_tokens": 25, "output_tokens": 15, "total_tokens": 40}, **overrides,
    }
    return (frame("response.created", 0, response=session) + b"".join(detail)
            + frame("response.completed", len(detail) + 1, response=response))


def multi_item_stream(change_terminal=lambda items: items, *, unfinished=False, opaque="opaque-fixture"):
    arguments = '{"item":"paper"}'
    text = {"type": "output_text", "text": "Fixture public statement.", "annotations": [], "logprobs": []}
    items = [
        {"id": "rs_fixture", "type": "reasoning", "status": None, "summary": [], "encrypted_content": opaque},
        {"id": "msg_fixture", "type": "message", "status": "completed", "role": "assistant",
         "content": [text], "fixture_flag": 1},
        {"id": "fc_fixture", "type": "function_call", "status": "completed", "name": "fixture_inventory",
         "call_id": "call_fixture", "arguments": arguments},
    ]
    details = []

    def add(kind, **fields):
        details.append(frame(kind, len(details) + 1, **fields))

    for index, item in enumerate(items):
        opening = {**item, "status": "in_progress"}
        for name in ("content", "arguments", "encrypted_content"):
            if name in opening:
                opening[name] = {"content": [], "arguments": "", "encrypted_content": None}[name]
        add("response.output_item.added", output_index=index, item=opening)
        if item["type"] == "message":
            add("response.output_text.delta", output_index=index, item_id=item["id"], content_index=0,
                delta=text["text"], logprobs=[])
        if item["type"] == "function_call":
            add("response.function_call_arguments.delta", output_index=index, item_id=item["id"], delta=arguments)
        if not unfinished or index < len(items) - 1:
            add("response.output_item.done", output_index=index, item=item)
    return completion(detail=details, output=change_terminal(copy.deepcopy(items)))


def omit_empty_metadata(items):
    del items[1]["content"][0]["logprobs"]
    return items


class RequestBroker(unittest.TestCase):
    def test_structured_catalog_allowlist_before_reservation(self):
        tools = [{"type": "function", "name": name} for name in sorted(wire.STRUCTURED_TOOLS)]
        omitted = {"type": "function", "name": "opencode_worktree_remove"}
        instruction = {"role": "developer", "content": wire.OUTPUT_INSTRUCTION}
        payload = request(tools=[*tools, omitted], input=[instruction])
        forwarded = json.loads(responses_format.prepare_request(payload, "fixture-luna", allowed=wire.STRUCTURED_TOOLS))
        self.assertEqual(forwarded["tools"], tools)
        for payload, reason in (
            (request(tools=tools[:-1]), wire.RequestReason.TOOLS),
            (request(tools=[*tools, tools[0]]), wire.RequestReason.TOOLS),
            (request(tools=[*tools, {"type": "function", "name": "shell"}]), wire.RequestReason.TOOLS),
            (request(tools=[*tools, omitted], tool_choice=omitted), wire.RequestReason.TOOL_CHOICE),
            (request(tools=tools, input=[{"type": "function_call", "call_id": "fixture",
                                        "name": omitted["name"], "arguments": "{}"}]), wire.RequestReason.TOOL_CALL),
        ):
            with self.subTest(reason=reason):
                ledger, send = Mock(), Mock()
                with self.assertRaises(wire.RequestStop) as raised:
                    gate.guarded_call(payload, "fixture-luna", ledger, send, allowed=wire.STRUCTURED_TOOLS)
                self.assertEqual(raised.exception.reason, reason)
                ledger.reserve.assert_not_called()
                send.assert_not_called()

    def test_shared_output_format_must_be_in_one_privileged_message_before_reservation(self):
        tools = [{"type": "function", "name": name} for name in sorted(wire.STRUCTURED_TOOLS)]
        instruction = {"role": "developer", "content": wire.OUTPUT_INSTRUCTION}
        for messages in (
            [],
            [{**instruction, "role": "user"}],
            [{**instruction, "role": "assistant"}],
            [instruction, instruction],
            [{"role": "system", "content": "Different format."}],
        ):
            with self.subTest(messages=len(messages)):
                ledger, send = Mock(), Mock()
                with self.assertRaises(wire.RequestStop) as raised:
                    gate.guarded_call(request(tools=tools, input=messages), "fixture-luna", ledger, send, allowed=wire.STRUCTURED_TOOLS)
                self.assertEqual(raised.exception.reason, wire.RequestReason.OUTPUT_FORMAT)
                ledger.reserve.assert_not_called()
                send.assert_not_called()
        for content in (instruction["content"], [{"type": "input_text", "text": instruction["content"]}]):
            inputs = [{**instruction, "content": content}]
            forwarded = json.loads(responses_format.prepare_request(request(tools=tools, input=inputs), "fixture-luna", allowed=wire.STRUCTURED_TOOLS))
            self.assertEqual(forwarded["input"], inputs)

    def test_reconciled_first_turn_and_locally_rejected_continuations(self):
        first = request("first synthetic turn")
        second = request("second synthetic turn")
        for body, extra, cap, reason in (
            (second, 1, BUDGET, "broker_request_truncated"),
            (b"synthetic private malformed data", 0, BUDGET, "request_json"),
            (request(store=True), 0, BUDGET, "request_settings"),
            (request(input=[{"type": "reasoning", "summary": None}]),
             0, BUDGET, "request_input_reasoning"),
            (request(input=[{"type": "function_call_output", "call_id": "fixture",
                             "output": {"text": "synthetic private tool data"}}]),
             0, BUDGET, "request_input_tool_result"),
            (first, 0, BUDGET, "request_replay"),
            (second, 0, BUDGET, "request_budget"),
        ):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as scratch:
                scratch = Path(scratch)
                ledger = gate.Ledger(scratch / "ledger", cap)
                ledger.start_slot()
                sender = Mock(return_value=completion())
                observer = Mock()
                address = scratch / "broker"
                with gate.UnixBroker(address, "fixture-luna", ledger, sender, observer) as broker:
                    def post(data, extra_bytes=0):
                        header = (f"POST {responses_format.PATH} HTTP/1.1\r\nHost: fixture\r\n"
                                  f"Content-Length: {len(data) + extra_bytes}\r\nConnection: close\r\n\r\n")
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                            client.settimeout(2)
                            client.connect(str(address))
                            client.sendall(header.encode() + data)
                            client.shutdown(socket.SHUT_WR)
                            broker.handle_request()
                            with client.makefile("rb") as reply:
                                return reply.read()

                    self.assertIn(b" 200 ", post(first).split(b"\r\n", 1)[0])
                    if reason == "request_budget":
                        ledger.cap = ledger.cost + gate.reservation(100)
                    rejected = post(body, extra)
                    self.assertIn(b" 400 ", rejected.split(b"\r\n", 1)[0])
                    self.assertNotIn(b"synthetic private", rejected)
                self.assertEqual(ledger.stop_reason, reason)
                self.assertTrue(ledger.stopped)
                self.assertEqual(ledger.count, 1)
                self.assertEqual(ledger.cost, gate.quote(25, 15))
                self.assertTrue((ledger.claims / "1.1.status").exists())
                self.assertFalse((ledger.claims / "1.2.claim").exists())
                sender.assert_called_once()
                observer.assert_called_once()

    def test_wrong_model_or_unsupported_billable_features_stop_locally(self):
        for change in (
            {"reasoning": {"effort": OTHER_EFFORT}}, {"store": True}, {"max_output_tokens": 8193},
            {"model": "unexpected"}, {"tools": [{"type": "web_search"}]},
            {"previous_response_id": "prior"}, {"service_tier": "priority"}, {"background": True},
            {"input": [{"role": "user", "content": [{"type": "input_image", "image_url": "fixture"}]}]},
            {"input": [{"type": "reasoning", "summary": [], "content": [{"type": "input_file"}]}]},
            {"tool_choice": {"type": "web_search"}}, {"models": ["another-model"]}, {"plugins": [{"id": "web"}]},
            {"provider": {"allow_fallbacks": True}}, {"prompt": {"id": "fixture"}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                responses_format.prepare_request(request(**change), "fixture-luna")
        sent = json.loads(responses_format.prepare_request(request(), "fixture-luna"))
        self.assertEqual(sent, {**json.loads(request()), "model": "fixture-luna", **request_additions(settings.AGENT)})

    def test_recorded_replies_from_each_provider_are_read_as_they_were_sent(self):
        """The fields differ between providers. These are the real ones."""
        replies = [reply for reply in json.loads(Path(__file__).with_name("recorded_replies.json").read_bytes())["replies"]
                   if "modelVersion" not in reply["events"][0]]
        self.assertEqual({reply["provider"] for reply in replies}, {"openai", "openrouter", "opencode"})
        for reply in replies:
            raw = b"".join(b"data: " + encode(event) + b"\n\n" for event in reply["events"])
            with (self.subTest(recording=reply["recording"]), patch.object(responses_format, "SERVED_MODEL", reply["model"]),
                  patch.object(responses_format, "EFFORT", reply["effort"])):
                _, usage = responses_format.attest_stream(raw)
                self.assertEqual(list(map(list, responses_format.announced(raw))), reply["announced"])
                self.assertEqual("reported_usd" in usage, reply["provider"] != "openai")

    def test_function_results_allow_text_and_reject_media_or_extra_fields(self):
        result = {"type": "function_call_output", "call_id": "call_fixture"}
        for output in ("fixture", [{"type": "input_text", "text": "fixture"}]):
            payload = request(input=[{**result, "output": output}])
            self.assertEqual(json.loads(responses_format.prepare_request(payload, "fixture-luna"))["input"][0]["output"], output)
        for output in (
            [{"type": "input_image", "image_url": "fixture"}],
            [{"type": "input_file", "file_id": "fixture"}],
            [{"type": "input_text", "text": "fixture", "file_id": "fixture"}],
            {"type": "input_text", "text": "fixture"},
        ):
            with self.subTest(output=output), self.assertRaises(ValueError):
                responses_format.prepare_request(request(input=[{**result, "output": output}]), "fixture-luna")

    def test_only_documented_assistant_phase_is_allowed_and_preserved(self):
        item = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "fixture"}]}
        for phase in (None, "commentary", "final_answer"):
            with self.subTest(phase=phase):
                tagged = {**item, "phase": phase}
                body = responses_format.prepare_request(request(input=[tagged]), "fixture-luna")
                self.assertEqual(json.loads(body)["input"], [tagged])
        for mutation in (
            {"phase": "in_progress"}, {"phase": True}, {"phase": ["commentary"]},
            {"role": "user", "phase": "commentary"}, {"role": "system", "phase": None},
            {"phase": "final_answer", "url": "fixture"}, {"phase": "final_answer", "content": [{"type": "input_image"}]},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(wire.RequestStop) as error:
                responses_format.prepare_request(request(input=[{**item, **mutation}]), "fixture-luna")
            self.assertEqual(error.exception.reason, wire.RequestReason.MESSAGE)

    def test_standard_empty_logprobs_are_allowed_only_on_output_text(self):
        part = {"type": "output_text", "text": "fixture", "annotations": [], "logprobs": []}
        opened = {"id": "msg_fixture", "role": "assistant", "type": "message", "content": []}
        item = {**opened, "content": [part]}
        ids = {"output_index": 0, "content_index": 0, "item_id": opened["id"]}
        frames = [
            frame("response.output_item.added", 1, output_index=0, item=opened),
            frame("response.content_part.added", 2, **ids, part={**part, "text": ""}),
            frame("response.output_text.delta", 3, **ids, delta="fixture", logprobs=[]),
            frame("response.output_text.done", 4, **ids, text="fixture", logprobs=[]),
            frame("response.content_part.done", 5, **ids, part=part),
            frame("response.output_item.done", 6, output_index=0, item=item),
        ]
        responses_format.attest_stream(completion(detail=frames, output=[item]))
        message = {"role": "assistant", "content": [part]}
        responses_format.prepare_request(request(input=[message]), "fixture-luna")
        for invalid in ({**part, "logprobs": [{"token": "fixture"}]}, {**part, "type": "input_text"}):
            with self.assertRaises(ValueError):
                responses_format.prepare_request(request(input=[{**message, "content": [invalid]}]), "fixture-luna")

    def test_only_one_completed_terminal_with_exact_attestation_counts(self):
        for reply in (
            completion(model="unexpected"), completion(id="other"), completion(response_id=""),
            completion(reasoning={"effort": OTHER_EFFORT}),
            completion() + completion(), b"data: {}\n\n",
            completion(usage={"input_tokens": 25.0, "output_tokens": 15, "total_tokens": 40}),
            completion().replace(b"event: response.created", b"event: response.completed"),
            completion(detail=[frame("response.in_progress", 0, response={})]),
            completion() + b"data: [DONE]\n\ndata: [DONE]\n\n",
        ):
            with self.assertRaises(ValueError):
                responses_format.attest_stream(reply)
        expected = ("resp_fixture", {"input_tokens": 25, "output_tokens": 15})
        self.assertEqual(responses_format.attest_stream(completion() + b"data: [DONE]\n\n"), expected)

    def test_output_item_identity_and_streamed_arguments_match_final_receipt(self):
        opened = {"id": "fc_fixture", "type": "function_call", "name": "shell",
                  "call_id": "call_fixture", "arguments": ""}
        completed = {**opened, "arguments": "{}"}

        def trace(*, item_id="fc_fixture", delta="{}", final_item=completed):
            detail = [
                frame("response.output_item.added", 1, output_index=0, item=opened),
                frame("response.function_call_arguments.delta", 2, output_index=0, item_id=item_id, delta=delta),
                frame("response.output_item.done", 3, output_index=0, item=completed),
            ]
            return completion(detail=detail, output=[final_item])

        responses_format.attest_stream(trace())
        for invalid in (trace(item_id="fc_other"), trace(delta="different"), trace(final_item=opened)):
            with self.assertRaises(ValueError):
                responses_format.attest_stream(invalid)

    def test_delta_mismatch_isolates_output_field_without_retaining_values(self):
        message = {"id": "msg_fixture", "type": "message", "role": "assistant", "content": []}
        reasoning = {"id": "rs_fixture", "type": "reasoning", "summary": [], "content": []}
        tool = {"id": "fc_fixture", "type": "function_call", "name": "fixture",
                "call_id": "call_fixture", "arguments": ""}
        shapes = {
            "function_call_arguments": (tool, "arguments", None, None),
            "output_text": (message, "content", "content_index", "output_text"),
            "reasoning_summary_text": (reasoning, "summary", "summary_index", "summary_text"),
            "reasoning_text": (reasoning, "content", "content_index", "reasoning_text"),
        }

        def response(detail, fragments, closed_text, *, detail_done=None):
            opening, field, index_key, part_type = shapes[detail]
            identifiers = {"output_index": 0, "item_id": opening["id"]}
            if index_key is not None:
                identifiers[index_key] = 0
            item = {**opening, "status": "completed"}
            item[field] = closed_text if part_type is None else [{"type": part_type, "text": closed_text}]
            frames = [frame("response.output_item.added", 1, output_index=0, item=opening)]
            for sequence, fragment in enumerate(fragments, 2):
                frames.append(frame(f"response.{detail}.delta", sequence, **identifiers, delta=fragment))
            if detail_done is not None:
                key = "arguments" if part_type is None else "text"
                frames.append(frame(f"response.{detail}.done", len(frames) + 1, **identifiers, **{key: detail_done}))
            frames.append(frame("response.output_item.done", len(frames) + 1, output_index=0, item=item))
            return completion(detail=frames, output=[item])

        marker = "fictional private marker"
        args = '{"fixture":1}'
        cases = (
            ("function_call_arguments", '{ "fixture" : 1 }', args, "output_delta_tool_argument_format"),
            ("function_call_arguments", '{"fixture":true}', args, "output_delta_tool_arguments"),
            ("function_call_arguments", '{"fixture":0,"fixture":1}', args, "output_delta_tool_arguments"),
            ("output_text", marker, "completed fictional public text", "output_delta_public_text"),
            ("reasoning_summary_text", marker, "completed fictional summary", "output_delta_reasoning_summary"),
            ("reasoning_text", marker, "completed fictional reasoning", "output_delta_reasoning_content"),
        )
        for detail, streamed, closed_text, expected in cases:
            with self.subTest(reason=expected), tempfile.TemporaryDirectory() as scratch:
                self.assertEqual(responses_format.attest_stream(response(detail, (closed_text[:1], closed_text[1:]), closed_text)),
                                 ("resp_fixture", {"input_tokens": 25, "output_tokens": 15}))
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                observer = Mock()
                sender = Mock(return_value=response(detail, (streamed[:1], streamed[1:]), closed_text,
                                                    detail_done=closed_text))
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, sender, observer)
                receipt = (ledger.claims / "1.1.status").read_text()
                self.assertEqual(json.loads(receipt), {"status": "unreconciled", "reason": expected, "maximum_usd": str(ledger.reserved)})
                self.assertNotIn(marker, receipt)
                self.assertEqual(ledger.cost, ledger.reserved)
                self.assertTrue(ledger.stopped)
                self.assertFalse(ledger.responses)
                observer.assert_not_called()
                sender.assert_called_once()
        with self.assertRaises(wire.ResponseStop) as raised:
            responses_format.attest_stream(response("output_text", (marker,), "completed fictional text", detail_done="wrong"))
        self.assertEqual(raised.exception.reason, wire.ResponseReason.DETAIL_MISMATCH)

    def test_binding_classifier_keeps_formatting_and_integrity_failures_distinct(self):
        responses_format.attest_stream(multi_item_stream())

        def change_argument(items):
            omit_empty_metadata(items)
            items[2]["arguments"] = '{"item":"ink"}'
            return items

        def change_only_type(items):
            items[1]["fixture_flag"] = True
            return items

        def change_metadata_and_type(items):
            return change_only_type(omit_empty_metadata(items))

        def change_identity(items):
            items[2]["id"] = "fc_other"
            return items

        for stream, expected in (
            (multi_item_stream(omit_empty_metadata), "output_empty_metadata"),
            (multi_item_stream(change_argument), "output_payload"),
            (multi_item_stream(change_only_type), "output_structure"),
            (multi_item_stream(change_metadata_and_type), "output_structure"),
            (multi_item_stream(lambda items: items[:-1]), "output_cardinality"),
            (multi_item_stream(lambda items: [items[1], items[0], items[2]]), "output_order"),
            (multi_item_stream(change_identity), "output_identity"),
            (multi_item_stream(unfinished=True), "output_items_unfinished"),
        ):
            with self.subTest(reason=expected), tempfile.TemporaryDirectory() as scratch:
                observer = Mock()
                sender = Mock(return_value=stream)
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, sender, observer)
                self.assertEqual(ledger.stop_reason, expected)
                self.assertEqual(ledger.cost, ledger.reserved)
                self.assertEqual(ledger.responses, set())
                self.assertEqual(json.loads((ledger.claims / "1.1.status").read_bytes()),
                                 {"status": "unreconciled", "reason": expected, "maximum_usd": str(ledger.reserved)})
                with self.assertRaises(ValueError):
                    gate.guarded_call(request("attempted replay"), "fixture-luna", ledger, sender, observer)
                sender.assert_called_once()
                observer.assert_not_called()

    def test_payload_categories_distinguish_representation_from_content_without_accepting(self):
        def tool_format(items):
            items[2]["arguments"] = '{ "item" : "paper" }'
            return items

        def tool_value(items):
            omit_empty_metadata(items)
            items[2]["arguments"] = '{"item":"ink"}'
            return items

        def opaque_added(items):
            items[0]["encrypted_content"] = "terminal-opaque-fixture"
            return items

        def multiple(items):
            tool_format(items)
            items[0]["summary"] = [{"type": "summary_text", "text": "Fictional summary."}]
            items[1]["content"][0]["text"] = "Changed public fixture."
            items[1]["fixture_flag"] = True
            return items

        for stream, fields in (
            (multi_item_stream(tool_format), ("tool_argument_format",)),
            (multi_item_stream(tool_value), ("tool_argument_value",)),
            (multi_item_stream(opaque_added, opaque=None), ("reasoning_opaque_added",)),
            (multi_item_stream(opaque_added), ("reasoning_opaque_payload",)),
            (multi_item_stream(multiple),
             ("other_output_structure", "public_output", "reasoning_summary", "tool_argument_format")),
        ):
            with self.subTest(fields=fields), self.assertRaises(responses_format.PayloadMismatch) as raised:
                responses_format.attest_stream(stream)
            self.assertEqual(raised.exception.fields, fields)
            self.assertEqual(raised.exception.reason, wire.ResponseReason.PAYLOAD)
        self.assertFalse(responses_format.argument_format_only('{"n":1}', '{"n":true}'))
        self.assertFalse(responses_format.argument_format_only('{"n":1,"n":2}', '{"n":2}'))

    def test_terminal_reasoning_variant_preserves_the_wire_and_other_bindings(self):
        def change_opaque(items):
            items[0]["encrypted_content"] = "fixture-opaque"
            return items

        stream = multi_item_stream(change_opaque)
        with tempfile.TemporaryDirectory() as scratch:
            ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
            ledger.start_slot()
            observer = Mock()
            result = gate.guarded_call(request(), "fixture-luna", ledger, lambda _: stream, observer)
            self.assertIs(result, stream)
            observer.assert_called_once_with(stream)
            self.assertEqual(ledger.cost, gate.quote(25, 15))

        def drop_opaque(items):
            del items[0]["encrypted_content"]
            return items

        for changes in (
            drop_opaque,
            lambda items: items[0].update(encrypted_content=""),
            lambda items: items[0].update(encrypted_content="other-length"),
            lambda items: items[0].update(encrypted_content=123),
            lambda items: items[0].update(id="rs_different"),
            lambda items: items[0].update(summary=[{"type": "summary_text", "text": "Different summary."}]),
            lambda items: items[0].update(status="completed"),
            lambda items: items[1]["content"][0].update(text="Different statement."),
            lambda items: items[1].update(fixture_flag=True),
            lambda items: items[2].update(arguments='{"item":"ink"}'),
            lambda items: items[2].update(call_id="call_different"),
        ):
            def change_two_fields(items):
                change_opaque(items)
                changes(items)
                return items

            with self.subTest(case=changes), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                sender = Mock(return_value=multi_item_stream(change_two_fields))
                observer = Mock()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, sender, observer)
                self.assertEqual(ledger.cost, ledger.reserved)
                self.assertTrue(ledger.stopped)
                observer.assert_not_called()
                with self.assertRaises(ValueError):
                    gate.guarded_call(request("after rejection"), "fixture-luna", ledger, sender, observer)
                sender.assert_called_once()

    def test_reused_receipt_across_slots_keeps_full_reservation_and_stops(self):
        with tempfile.TemporaryDirectory() as scratch:
            ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
            ledger.start_slot()
            gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion())
            ledger.start_slot()
            before = ledger.cost
            with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion())
            self.assertTrue(ledger.stopped)
            self.assertEqual(ledger.cost - before, ledger.reserved)
            self.assertEqual(json.loads((ledger.claims / "2.1.status").read_bytes()),
                             {"status": "unreconciled", "reason": "response_replay", "maximum_usd": str(ledger.reserved), "response_id": "resp_fixture"})

    def test_slot_count_and_replay_limit(self):
        with tempfile.TemporaryDirectory() as scratch:
            ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
            ledger.start_slot()
            calls = []

            def send(body):
                calls.append(body)
                return completion(f"resp_fixture_{len(calls)}")

            for index in range(gate.CALL_LIMIT):
                gate.guarded_call(request(f"fixture-{index}"), "fixture-luna", ledger, send)
                with self.assertRaises(ValueError):
                    gate.guarded_call(request(f"fixture-{index}"), "fixture-luna", ledger, send)
            with self.assertRaises(ValueError):
                gate.guarded_call(request("over slot limit"), "fixture-luna", ledger, send)
            self.assertEqual(len(calls), gate.CALL_LIMIT)
            self.assertEqual(ledger.cost, gate.CALL_LIMIT * gate.quote(25, 15))
            for _ in range(gate.SLOT_LIMIT - 1):
                ledger.start_slot()
            with self.assertRaises(ValueError):
                ledger.start_slot()

    def test_no_request_when_remaining_cap_cannot_cover_full_reservation(self):
        with tempfile.TemporaryDirectory() as scratch:
            ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
            ledger.start_slot()
            gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion())
            held = json.loads((ledger.claims / "1.1.claim").read_bytes())["maximum_usd"]
            size = len(responses_format.prepare_request(request(), "fixture-luna", allowed=None))
            self.assertEqual(Decimal(held), gate.quote(size + gate.TEMPLATE_TOKENS, wire.MAX_OUTPUT_TOKENS))
            ledger.cap = ledger.cost + gate.quote(size + gate.TEMPLATE_TOKENS, wire.MAX_OUTPUT_TOKENS)
            with self.assertRaises(ValueError):
                gate.guarded_call(request("over budget by more than the first request"), "fixture-luna", ledger, lambda _: self.fail("called upstream"))

    def test_charge_above_reservation_is_recorded_and_withheld(self):
        with tempfile.TemporaryDirectory() as scratch:
            ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
            ledger.start_slot()
            usage = {"input_tokens": 900_000, "output_tokens": 15, "total_tokens": 900_015}
            with self.assertRaises(ValueError):
                gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion(usage=usage))
            self.assertEqual((ledger.stopped, ledger.stop_reason), (True, "charge_above_reservation"))
            self.assertEqual(ledger.cost, gate.quote(900_000, 15))
            self.assertEqual(Decimal(json.loads((ledger.claims / "1.1.status").read_bytes())["maximum_usd"]), ledger.cost)
            with self.assertRaises(ValueError):
                gate.guarded_call(request("after stop"), "fixture-luna", ledger, lambda _: self.fail("called upstream"))

    def test_a_higher_reported_cost_counts_and_ends_the_run(self):
        ours = gate.quote(25, 15)
        for cost, counted, stop in ((0, ours, None), (float(ours), ours, None), (None, ours, None),
                                    (0.011, Decimal("0.011"), "price_above_list"), (9, Decimal(9), "charge_above_reservation")):
            with self.subTest(cost=cost), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                usage = {"input_tokens": 25, "output_tokens": 15, "total_tokens": 40, "cost": cost}
                call = lambda: gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion(usage=usage))
                if stop:
                    with self.assertRaisesRegex(ValueError, "^charge above"):
                        call()
                else:
                    call()
                self.assertEqual((ledger.stop_reason, ledger.cost), (stop, counted))
                self.assertEqual("above_list" in json.loads((ledger.claims / "1.1.status").read_bytes()), stop is not None)
        for ending, reason in (({"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}}, "response_incomplete_output_limit"),
                               ({"status": "failed", "error": {"code": "server_error"}}, "response_failed_server"), ({"model": "another-model"}, "response_identity")):
            for cost, tokens, counted, stop in ((None, 25, None, reason), (0.011, 25, None, "price_above_list"), (9, 25, 9, "charge_above_reservation"),
                                                (9, 0, 9, "charge_above_reservation"), ("9", 25, None, reason)):
                with self.subTest(refused=reason, cost=cost, tokens=tokens), tempfile.TemporaryDirectory() as scratch:
                    ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                    ledger.start_slot()
                    usage = {"input_tokens": tokens, "output_tokens": 15, "total_tokens": tokens + 15, "cost": cost}
                    with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                        gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion(usage=usage, **ending))
                    self.assertEqual((ledger.stop_reason, ledger.cost), (stop, counted or ledger.reserved))
                    status = json.loads((ledger.claims / "1.1.status").read_bytes())
                    self.assertEqual("above_list" in status, type(cost) in (int, float) and tokens > 0)
        for cost in ("0.1", -1, True, [1]):
            with self.subTest(cost=cost), self.assertRaises(wire.ResponseStop):
                responses_format.attest_stream(completion(usage={"input_tokens": 25, "output_tokens": 15, "total_tokens": 40, "cost": cost}))

    def test_a_reported_cost_is_found_however_the_refused_reply_is_broken(self):
        usage = {"input_tokens": 25, "output_tokens": 15, "total_tokens": 40, "cost": 9}
        refused = lambda **changes: completion(usage={**usage, **changes}, status="failed", error={"code": "server_error"})
        whole = refused()
        lines = lambda raw: raw.replace(b', "', b',\ndata: "')
        before = completion(usage={**usage, "cost": None})
        cut = Mock(side_effect=IncompleteRead(whole))
        cases = {
            "several lines": whole.replace(b', "usage"', b',\ndata: "usage"'), "no blank line at the end": whole[:-1],
            "no blank line between events": whole.replace(b"\n\n", b"\n"), "cut off later": whole + b'event: x\ndata: {"resp',
            "several lines and no blank line between events": lines(before + whole).replace(b"\n\n", b"\n"),
            "the charge comes first": lines(whole + before).replace(b"\n\n", b"\n"),
            "the next event is cut off": lines(whole).replace(b"\n\n", b"\n") + lines(before)[:-40],
            "an earlier event is broken": lines(before)[:-40] + b"\n\n" + lines(whole),
            "other line endings": whole.replace(b"\n", b"\r"), "not text": whole + b"data: \xff\n\n",
            "a bad number beside it": refused(input_tokens=25.5), "only a cost": refused(input_tokens=None, output_tokens=None),
            "a repeated field": whole.replace(b'"usage"', b'"id": "other", "usage"'), "not JSON": whole.replace(b'"usage"', b'"x": NaN, "usage"'),
            "lost connection": cut,
        }
        for label, reply in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as scratch:
                self.assertNotEqual(reply, whole)
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, reply if reply is cut else lambda _: reply)
                self.assertEqual((ledger.stop_reason, ledger.cost), ("charge_above_reservation", Decimal(9)))
                self.assertEqual("above_list" in json.loads((ledger.claims / "1.1.status").read_bytes()),
                                 label not in ("a bad number beside it", "only a cost"))

    def test_the_key_travels_only_in_the_header_of_its_provider(self):
        opener = Mock()
        opener.open.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            gate.exchange(b"{}", "https://fixture.invalid/v1", "fixture-key", opener)
        sent = opener.open.call_args.args[0]
        route = settings.AGENT_ROUTE
        self.assertEqual({name.lower(): value for name, value in sent.header_items()}[route.header.lower()], route.prefix + "fixture-key")
        self.assertEqual(str(sent.header_items()).count("fixture-key"), 1)
        self.assertNotIn("fixture-key", sent.full_url)
        self.assertIn("agent-toolkit", sent.get_header("User-agent"))

    def test_refused_response_keeps_its_reservation_or_a_higher_checked_charge(self):
        def reject(_):
            raise ValueError("fixture announcement")

        start = frame("response.created", 0, response={"id": "resp_fixture", "model": wire.SERVED_MODEL, "output": []})
        for tokens in (25, 900_000):
            usage = {"input_tokens": tokens, "output_tokens": 15, "total_tokens": tokens + 15}
            failed = start + frame("response.failed", 1, response={
                "id": "resp_fixture", "model": wire.SERVED_MODEL, "error": {"code": "server_error"}, "usage": usage})
            for stream, observe, replayed, reason in (
                (completion(usage=usage), reject, False, "tool_or_public_announcement_validation"),
                (completion(usage=usage), None, True, "response_replay"),
                (failed, None, False, "response_failed_server"),
            ):
                with self.subTest(reason, tokens=tokens), tempfile.TemporaryDirectory() as scratch:
                    ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                    if replayed:
                        ledger.responses.add("resp_fixture")
                    ledger.start_slot()
                    with self.assertRaises(ValueError):
                        gate.guarded_call(request(), "fixture-luna", ledger, lambda _: stream, observe)
                    status = json.loads((ledger.claims / "1.1.status").read_bytes())
                    # A failed reply is paid for as well.
                    proven = tokens == 900_000
                    expected = "charge_above_reservation" if proven else reason
                    charge = gate.quote(900_000, 15) if proven else ledger.reserved
                    self.assertEqual((ledger.stopped, ledger.stop_reason, status["reason"]), (True, expected, expected))
                    self.assertEqual((ledger.cost, Decimal(status["maximum_usd"])), (charge, charge))
                    # A complete response that is refused still uses up its identity.
                    self.assertEqual(status.get("response_id") in ledger.responses, stream != failed)

    def test_uncertain_response_consumes_reservation_and_stops_run(self):
        def fail(_):
            raise TimeoutError("fixture private text")

        with tempfile.TemporaryDirectory() as scratch:
            ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
            ledger.start_slot()
            with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                gate.guarded_call(request(), "fixture-luna", ledger, fail)
            self.assertEqual(ledger.cost, ledger.reserved)
            self.assertTrue(ledger.stopped)
            self.assertEqual(json.loads((ledger.claims / "1.1.status").read_bytes()),
                             {"status": "unreconciled", "reason": "timeout", "maximum_usd": str(ledger.reserved)})
            with self.assertRaises(ValueError):
                gate.guarded_call(request("after stop"), "fixture-luna", ledger, lambda _: self.fail("called upstream"))

    def test_redacted_stop_reasons_preserve_the_claim_and_full_reservation(self):
        opener = Mock()
        opener.open.side_effect = HTTPError(
            "https://fixture.invalid", 400, "fixture private error", {}, io.BytesIO(b"fixture private body"),
        )

        def reject_http(body):
            return gate.exchange(body, "https://fixture.invalid/openai/v1/responses", "fixture-key", opener)

        def reject_observation(_):
            raise ValueError("fixture private announcement")

        for send, observe, expected in (
            (reject_http, None, "http_bad_request"),
            (lambda _: b"data: {}\n\n", reject_observation, "sse_sequence"),
            (lambda _: completion(), reject_observation, "tool_or_public_announcement_validation"),
        ):
            with self.subTest(reason=expected), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, send, observe)
                receipt = (ledger.claims / "1.1.status").read_text()
                self.assertEqual(json.loads(receipt), {
                    "status": "unreconciled", "reason": expected, "maximum_usd": str(ledger.reserved),
                    **({"response_id": "resp_fixture"} if "announcement" in expected else {})})
                self.assertEqual(ledger.stop_reason, expected)
                self.assertEqual(ledger.cost, ledger.reserved)
                self.assertNotIn("fixture private", receipt)
                self.assertNotIn("fixture-key", receipt)
                self.assertTrue(ledger.stopped)
        opener.open.assert_called_once()
        self.assertEqual(opener.open.call_args.kwargs["timeout"], gate.AGENT_RESPONSE_SECONDS)

    def test_specific_response_stops_seal_only_fixed_reasons(self):
        private = "fictional private marker"
        response = {"id": "resp_fixture", "model": wire.SERVED_MODEL, "output": []}
        start = frame("response.created", 0, response=response)
        item = {"id": "msg_fixture", "type": "message", "role": "assistant", "content": []}
        add = frame("response.output_item.added", 1, output_index=0, item=item)
        event = {"item_id": item["id"], "output_index": 0, "content_index": 0}
        detail = frame("response.output_text.done", 2, **event, text=private)
        invalid_role = {**item, "role": private}
        call = {"id": "fc_fixture", "type": "function_call", "name": "fixture", "call_id": "call_fixture"}
        cases = (
            (start + b"data: \xff\n\n", "response_utf8"),
            (start + b'data: {"fictional private marker":}\n\n', "sse_event_json"),
            (start + b'data: {"fictional private marker":0,"fictional private marker":1}\n\n', "sse_event_json"),
            (start, "response_completion_missing"),
            (start + frame("error", 1, message=private), "response_error_event"),
            (start + frame("response.failed", 1, response={**response, "error": {"message": private}}),
             "response_failed"),
            (start + frame("response.failed", 1, response={**response, "id": private}), "response_identity"),
            (start + frame("response.incomplete", 1, response={
                **response, "incomplete_details": {"reason": "max_output_tokens", "message": private},
            }), "response_incomplete_output_limit"),
            (start + frame("response.incomplete", 1, response={
                **response, "incomplete_details": {"reason": "max_output_tokens"},
            }) + b"data: [DONE]\n\n", "response_incomplete_output_limit"),
            (start + frame("response.failed", 1, response={**response, "error": {"code": "server_error"}})
             + b"data: [DONE]\n\n", "response_failed_server"),
            (start + frame("error", 1, code="rate_limit_exceeded") + b"data: [DONE]\n\n", "response_failed_throttled"),
            (completion(status="incomplete", incomplete_details={"reason": "content_filter"}),
             "response_incomplete_content_filter"),
            (completion(status="incomplete", incomplete_details={"reason": private}), "response_incomplete"),
            (start + add + frame("response.in_progress", 2, response=response), "response_progress_after_output"),
            (start + frame("response.output_item.added", 1, item=item), "response_event_index"),
            (start + frame("response.output_item.added", 1, output_index=0, item={"type": private}),
             "response_item_start"),
            (start + frame("response.output_item.added", 1, output_index=1, item=item),
             "response_item_order_or_duplicate"),
            (start + frame("response.output_item.done", 1, output_index=0, item=item), "response_item_not_open"),
            (start + add + frame("response.output_item.done", 2, output_index=0, item={**item, "id": private}),
             "response_item_completion_binding"),
            (start + frame("response.output_item.added", 1, output_index=0, item=invalid_role)
             + frame("response.output_item.done", 2, output_index=0, item=invalid_role), "response_item_role"),
            (start + frame("response.output_item.added", 1, output_index=0, item=call)
             + frame("response.output_item.done", 2, output_index=0, item={**call, "arguments": [private]}),
             "response_function_call_shape"),
            (start + add + frame("response.output_text.delta", 2, **{**event, "content_index": -1}, delta=private),
             "output_detail_kind_or_index"),
            (start + add + frame("response.output_text.delta", 2, **event, delta=private, logprobs=[private]),
             "output_detail_logprobs"),
            (start + add + detail + frame("response.output_text.done", 3, **event, text=private),
             "output_detail_duplicate"),
            (start + add + frame("response.output_text.done", 2, **event, text=[private]),
             "output_detail_completion"),
            (start + add + detail + frame("response.output_item.done", 3, output_index=0, item=item),
             "output_detail_mismatch"),
        )
        for stream, expected in cases:
            with self.subTest(reason=expected), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                observer = Mock()
                sender = Mock(return_value=stream)
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, sender, observer)
                receipt = (ledger.claims / "1.1.status").read_text()
                self.assertNotIn(private, receipt)
                self.assertEqual(json.loads(receipt), {"status": "unreconciled", "reason": expected, "maximum_usd": str(ledger.reserved)})
                self.assertEqual(ledger.stop_reason, expected)
                self.assertEqual(ledger.cost, ledger.reserved)
                self.assertTrue(ledger.stopped)
                self.assertFalse(ledger.pending)
                self.assertEqual(ledger.responses, set())
                observer.assert_not_called()
                sender.assert_called_once()

    def test_unexpected_validator_exceptions_are_redacted_by_type(self):
        for error, expected in (
            (RecursionError("fictional private nesting marker"), "response_nesting_limit"),
            (ValueError("sse_event_json"), "response_validator_error"),
        ):
            with (
                self.subTest(reason=expected),
                tempfile.TemporaryDirectory() as scratch,
                patch.object(gate.FORMAT, "attest_stream", side_effect=error),
            ):
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, lambda _: completion())
                receipt = (ledger.claims / "1.1.status").read_text()
                self.assertEqual(json.loads(receipt), {"status": "unreconciled", "reason": expected, "maximum_usd": str(ledger.reserved)})
                self.assertTrue(ledger.stopped)
                self.assertEqual(ledger.cost, ledger.reserved)

    def test_provider_failures_report_only_known_categories(self):
        marker = "fictional private provider detail"
        response = {"id": "resp_fixture", "model": wire.SERVED_MODEL, "output": []}
        start = frame("response.created", 0, response=response)
        cases = (
            (start + frame("response.failed", 1, response={
                **response, "error": {"code": "server_error", "message": marker},
            }), "response_failed_server"),
            (completion(status="failed", error={"code": "rate_limit_exceeded", "message": marker}),
             "response_failed_throttled"),
            (start + frame("error", 1, code="invalid_prompt", message=marker), "response_failed_request"),
            (frame("error", 0, error={"type": "too_many_requests", "code": "no_capacity", "message": marker}),
             "response_failed_capacity"),
            (start + frame("error", 1, error={"type": "forbidden", "code": marker, "message": marker}),
             "response_failed_forbidden"),
            (start + frame("error", 1, error={"type": "user_error", "message": marker}), "response_failed_request"),
            (start + frame("response.failed", 1, response={
                **response, "error": {"code": marker, "type": ["server_error"], "message": "server_error"},
            }), "response_failed"),
            (start + frame("response.failed", 1, response={
                **response, "id": "other_response", "error": {"code": "server_error", "message": marker},
            }), "response_identity"),
        )
        for stream, expected in cases:
            with self.subTest(reason=expected), tempfile.TemporaryDirectory() as scratch:
                ledger = gate.Ledger(Path(scratch) / "ledger", BUDGET)
                ledger.start_slot()
                observer = Mock()
                with self.assertRaisesRegex(ValueError, "^response not reconciled$"):
                    gate.guarded_call(request(), "fixture-luna", ledger, lambda _: stream, observer)
                receipt = (ledger.claims / "1.1.status").read_text()
                self.assertEqual(json.loads(receipt), {"status": "unreconciled", "reason": expected, "maximum_usd": str(ledger.reserved)})
                self.assertNotIn(marker, receipt)
                self.assertEqual(ledger.cost, ledger.reserved)
                self.assertTrue(ledger.stopped)
                observer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
