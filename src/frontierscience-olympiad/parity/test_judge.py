"""Offline protocol check with synthetic credentials and question."""
import asyncio
import json
import os
import runpy
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from inspect_ai.model import ChatMessageUser, ModelName
from inspect_ai.scorer import Target
from inspect_ai.solver import TaskState
from task import olympiad_score

calls = []


class MockJudge(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append((self.path, self.headers.get("Authorization"), body))
        reply = dict(id="chatcmpl-test", model="test-model", created=1,
                     object="chat.completion", choices=[dict(index=0, finish_reason="stop",
                     message=dict(role="assistant", content="GRADE: C"))])
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(reply).encode())


async def test():
    question = "What is two plus two?"
    state = TaskState(model=ModelName("mockllm/model"), sample_id="dummy", epoch=1,
                      input=question, messages=[ChatMessageUser(content=question)],
                      metadata={"task_id": "dummy", "problem": question})
    state.store.set("answer", "4")
    with tempfile.TemporaryDirectory() as folder:
        result = await olympiad_score(folder, "openai/test-model")(state, Target("4"))
        assert result.value == 1
        tests = Path(__file__).resolve().parents[1] / "src/frontierscience_olympiad/task-template/tests"
        module = runpy.run_path(str(tests / "grade.py"))
        tmp = Path(folder)
        (tmp / "sample.json").write_text(json.dumps(dict(problem=question, answer="4")))
        (tmp / "prompt.txt").write_bytes((tests / "prompt.txt").read_bytes())
        module["grade"].__globals__["HERE"] = tmp
        assert await module["grade"]("4", module["get_judge"]()) == 1
    assert len(calls) == 2 and calls[0] == calls[1]
    path, auth, data = calls[0]
    assert path == "/v1/chat/completions" and auth == "Bearer test-only"
    assert data["model"] == "test-model"
    print("Identical judge chat requests and binary scores on both arms")


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 0), MockJudge) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with patch.dict(os.environ, {"JUDGE_MODEL": "test-model", "JUDGE_API_KEY": "test-only", "NO_PROXY": "127.0.0.1",
                                     "JUDGE_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1"}):
            asyncio.run(test())
