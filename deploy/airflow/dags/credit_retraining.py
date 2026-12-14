"""Batch monitoring and candidate release pipeline."""

from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.operators.python import PythonOperator, get_current_context


def monitor_and_retrain():
    from scripts.model_training.retrain import run_s3

    context = get_current_context()
    conf = context["dag_run"].conf or {}
    trigger = conf.get("trigger", "schedule")
    if trigger not in ("schedule", "data", "drift"):
        raise ValueError("Invalid trigger")
    return run_s3(conf.get("data_key", "incoming/latest.csv"), trigger, conf.get("version_id"))


with DAG(
    dag_id="credit_model_retraining",
    description="Monitor a versioned credit scoring batch and publish a validated model candidate",
    start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    schedule="15 3 * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["scoring", "mlops"],
) as dag:
    PythonOperator(
        task_id="monitor_and_build_candidate",
        python_callable=monitor_and_retrain,
        execution_timeout=timedelta(minutes=45),
    )
