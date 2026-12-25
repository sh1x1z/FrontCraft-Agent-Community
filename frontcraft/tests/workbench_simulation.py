"""Start the temporary workbench API with local Responses fixtures only."""

import json
import sys

from apps.api.server import create_server
from engine.responses_adapter import ResponsesAdapter
from engine.task_runtime import TaskRuntime


def simulate(payload: dict) -> dict:
    tool = payload["tools"][0]["name"]
    instruction = json.loads(payload["input"])["instruction"]
    if tool == "recommend_layout":
        args = {"choice": "A"}
    elif instruction in ("突出失败原因", "让失败原因更醒目"):
        args = {}
    else:
        tool = "unsupported"
        args = {}
    return {"status": "completed", "usage": {"input_tokens": 31, "output_tokens": 7},
            "output": [{"type": "function_call", "name": tool, "arguments": json.dumps(args)}]}


def main() -> None:
    db, port = sys.argv[1:]
    runtime = TaskRuntime(db, simulation_adapter=ResponsesAdapter("offline-example", simulate))
    try:
        with create_server(runtime, port=int(port)) as server:
            server.serve_forever()
    finally:
        runtime.close()


if __name__ == "__main__":
    main()
