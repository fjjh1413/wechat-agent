from typing import Protocol

from wechat_agent.domain import JobRunRequest
from wechat_agent.worker.tasks import run_job_task


class JobTaskQueue(Protocol):
    def enqueue_run_job(self, job_id: str, request: JobRunRequest) -> str: ...


class CeleryJobTaskQueue:
    def enqueue_run_job(self, job_id: str, request: JobRunRequest) -> str:
        result = run_job_task.delay(job_id, request.model_dump(mode="json"))
        return str(result.id)


def get_job_task_queue() -> JobTaskQueue:
    return CeleryJobTaskQueue()
