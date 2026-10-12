import asyncio
import threading

import pytest

from mbi_api.job_store import JobRunner, JobStore


@pytest.mark.asyncio
async def test_shutdown_waits_for_jobs_before_releasing_runtime(tmp_path):
    runner = JobRunner(JobStore(tmp_path / "jobs.sqlite"))
    release = threading.Event()
    started = threading.Event()

    def operation():
        started.set()
        assert release.wait(3)
        return {"succeeded": True}

    job = await runner.submit_job("mti", "test", "test", operation)
    assert await asyncio.to_thread(started.wait, 3)
    shutdown = asyncio.create_task(runner.shutdown())
    await asyncio.sleep(0)
    assert not shutdown.done()
    release.set()
    await shutdown
    assert runner.store.get_job(job.id).status == "succeeded"
    with pytest.raises(RuntimeError, match="shutting down"):
        await runner.submit_job("mti", "test", "test", lambda: None)
