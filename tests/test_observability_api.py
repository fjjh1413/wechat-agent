from fastapi.testclient import TestClient

from wechat_agent.api.app import create_app
from wechat_agent.persistence.models import JobStatus, ModelCallStatus
from wechat_agent.persistence.repositories import JobRepository, ModelCallRepository


def test_observability_summary_reports_failures_and_model_costs(attach_test_database) -> None:
    app = create_app()
    session_factory = attach_test_database(app)
    with session_factory() as session:
        jobs = JobRepository(session)
        failed = jobs.create_job(topic="Failed topic")
        needs_revision = jobs.create_job(topic="Needs revision topic")
        jobs.create_job(topic="Healthy topic")
        jobs.set_status(failed.id, JobStatus.FAILED, error_message="Provider unavailable")
        jobs.set_status(
            needs_revision.id,
            JobStatus.NEEDS_REVISION,
            error_message="Quality check failed",
        )
        model_calls = ModelCallRepository(session)
        model_calls.create_model_call(
            model="openai/gpt-5-mini",
            provider="openai",
            status=ModelCallStatus.SUCCEEDED,
            total_tokens=120,
            cost_usd=0.012,
        )
        model_calls.create_model_call(
            model="openai/gpt-5-mini",
            provider="openai",
            status=ModelCallStatus.FAILED,
            error_message="LLM unavailable",
        )
        session.commit()

    client = TestClient(app)

    response = client.get("/observability/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["jobs_by_status"]["failed"] == 1
    assert body["jobs_by_status"]["needs_revision"] == 1
    assert body["model_costs"] == {
        "call_count": 2,
        "failed_count": 1,
        "total_tokens": 120,
        "cost_usd": 0.012,
    }
    assert [failure["topic"] for failure in body["recent_failures"]] == [
        "Needs revision topic",
        "Failed topic",
    ]
