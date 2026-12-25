"""Offline ticket-live transport exercising the production wire converters."""

import json
from unittest.mock import Mock

from engine.provider_config import load_provider_config
from engine.provider_transport import send_once
from engine.ticket_model import ticket_model_response
from evals.provider_contract_evaluation import EXPECTED_ROUTES, FAKE_KEY, _FixtureResponse


class TicketGenerationFixture:
    def __init__(self, provider):
        self.config = load_provider_config({
            "FRONTCRAFT_PROVIDER": provider, "DASHSCOPE_WORKSPACE_ID": "ws-fixture", "DASHSCOPE_MODEL": "qwen-plus",
        })
        self.requests = []

    def send(self, payload):
        connection = Mock()
        factory = Mock(return_value=connection)

        def reply():
            method, path = connection.request.call_args.args
            route = (factory.call_args.args[0], path)
            if method != "POST" or route != EXPECTED_ROUTES[self.config.provider]:
                raise AssertionError("Unexpected ticket route")
            body = connection.request.call_args.kwargs["body"]
            self.requests.append(body)
            wire = json.loads(body)
            if self.config.protocol == "responses":
                return _FixtureResponse(ticket_model_response(wire))
            result = ticket_model_response({"input": wire["messages"][1]["content"]})
            call = result["output"][0]
            function = {"name": call["name"], "arguments": call["arguments"]}
            return _FixtureResponse({
                "choices": [{"message": {"tool_calls": [{"type": "function", "function": function}]}}],
                "usage": {"prompt_tokens": result["usage"]["input_tokens"],
                          "completion_tokens": result["usage"]["output_tokens"]},
            })

        connection.getresponse.side_effect = reply
        result = send_once(FAKE_KEY, payload, self.config, connection_factory=factory)
        connection.request.assert_called_once()
        connection.close.assert_called_once()
        return result
