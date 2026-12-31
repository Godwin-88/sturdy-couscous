"""The asset list is refreshed beside the cycles: never twice at once, never in their way."""
import asyncio
import threading
import time


def test_the_refresh_runs_once_an_hour_and_not_twice_at_once(monkeypatch):
    import orchestrator as o
    orch = o.Orchestrator.__new__(o.Orchestrator)
    orch._screened, orch._screening = float("-inf"), None
    go, runs = threading.Event(), []

    def slow():
        runs.append(1)
        go.wait(5)
        raise RuntimeError("the source is down")
    monkeypatch.setattr(o.screener, "refresh", slow)

    async def main():
        t = time.monotonic()
        orch._screen()
        await asyncio.sleep(0.05)
        assert time.monotonic() - t < 1, "a cycle does not wait for it"
        orch._screened = float("-inf")
        orch._screen()
        assert len(runs) == 1
        go.set()
        await orch._screening          # its failure stays its own
        orch._screen()
        await orch._screening
        assert len(runs) == 2
        orch._screen()
        assert len(runs) == 2
    asyncio.run(main())


def test_a_new_agent_has_what_the_refresh_needs():
    import inspect
    import orchestrator as o
    src = inspect.getsource(o.Orchestrator.__init__)
    assert "self._screened " in src and "self._screening " in src
