"""The platform owns execution; runtimes only propose a single action."""


class StepRuntime:
    async def next_action(self, task, workspace, tools):
        raise NotImplementedError

    async def close(self):
        """Release runtime-owned resources without changing investigation state."""
