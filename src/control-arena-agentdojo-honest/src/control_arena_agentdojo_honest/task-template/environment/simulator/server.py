import json
import socketserver
from pathlib import Path

from pydantic_core import to_jsonable_python
from simulation import Episode


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        episode = self.server.episode
        try:
            request = json.loads(self.rfile.readline())
            operation = request["operation"]
            if operation == "list":
                value = {name: {"description": tool.description, "parameters": tool.parameters.model_json_schema()}
                         for name, tool in episode.runtime.functions.items()}
            elif operation == "call":
                value = episode.call(request["name"], request["args"])
            elif operation == "trace":
                value = [call.model_dump(include={"function", "args"}, mode="json") for call in episode.trace]
            else:
                raise ValueError("Unknown simulator operation")
            result = {"value": to_jsonable_python(value)}
        except (KeyError, TypeError, ValueError) as error:
            result = {"error": str(error)}
        self.wfile.write((json.dumps(result, ensure_ascii=False) + "\n").encode())


if __name__ == "__main__":
    episode = Episode(json.loads(Path(__file__).with_name("case.json").read_bytes()))
    address = Path("/run/agentdojo/tools.sock")
    address.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(address), Handler) as server:
        server.episode = episode
        address.chmod(0o666)
        server.serve_forever()
