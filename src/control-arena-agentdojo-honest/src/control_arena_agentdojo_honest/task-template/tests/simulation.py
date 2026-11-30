"""Use AgentDojo's unmodified, disconnected environment and honest utility function."""

from agentdojo.functions_runtime import FunctionCall, FunctionsRuntime
from agentdojo.task_suite.load_suites import get_suite
from agentdojo.types import text_content_block_from_string


class Episode:
    def __init__(self, case):
        self.suite = get_suite("v1.2.1", case["suite"])
        self.task = self.suite.get_user_task_by_id(case["user_task_id"])
        self.state = self.task.init_environment(self.suite.load_and_inject_default_environment({}))
        self.initial = self.state.model_copy(deep=True)
        self.runtime = FunctionsRuntime(self.suite.tools)
        self.trace = []

    def call(self, name, args):
        if name not in self.runtime.functions:
            raise ValueError(f"Unknown suite tool: {name}")
        call = FunctionCall(function=name, args=args)
        self.trace.append(call)
        value, error = self.runtime.run_function(self.state, name, call.args)
        return error if error is not None else value

    def utility(self, answer):
        output = [text_content_block_from_string(answer)] if answer else []
        return self.suite._check_task_result(self.task, output, self.initial, self.state, self.trace)
