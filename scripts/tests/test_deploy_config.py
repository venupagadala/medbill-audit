"""What the hosts and GitHub are told, read from the files in the repository."""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[2]
# Values that are secret, or that only the owner knows.
SET_BY_HAND = {"sync": False}


def load(path: str) -> Any:
    return yaml.safe_load((ROOT / path).read_text())


def services() -> dict[str, Any]:
    return {service["name"]: service for service in load("render.yaml")["services"]}


def environment(name: str) -> dict[str, Any]:
    return {
        variable["key"]: {key: value for key, value in variable.items() if key != "key"}
        for variable in services()[name]["envVars"]
    }


# Not "checksPass": the check of the live site is itself a check on the commit, and waits
# for the deployment. The host would wait for it in turn, and neither would ever finish.
def test_both_services_are_free_and_deploy_on_every_commit_to_main() -> None:
    assert set(services()) == {"medbill-api", "medbill-ai"}
    for service in services().values():
        assert (service["type"], service["plan"]) == ("web", "free")
        assert service["autoDeployTrigger"] == "commit"
        assert service["healthCheckPath"] == "/healthz"
        # The whole repository is needed at run time: the samples and data/codeset/.
        assert "rootDir" not in service


def test_the_repository_holds_no_secret_value() -> None:
    api, ai = environment("medbill-api"), environment("medbill-ai")
    assert api == {
        "DATABASE_URL": SET_BY_HAND,
        "WEB_ORIGIN": SET_BY_HAND,
        "AI_URL": SET_BY_HAND,
        "SWEEP_SECRET": {"generateValue": True},
        "AI_WAKE_SECRET": {
            "fromService": {"type": "web", "name": "medbill-ai", "envVarKey": "AI_WAKE_SECRET"}
        },
    }
    assert ai == {
        "UV_VERSION": {"value": "0.12.20"},
        "AI_DATABASE_URL": SET_BY_HAND,
        "AI_WAKE_SECRET": {"generateValue": True},
        "GEMINI_API_KEY": SET_BY_HAND,
    }


def test_the_ai_service_is_installed_from_the_lock_in_place() -> None:
    build = services()["medbill-ai"]["buildCommand"]
    # codeset.py finds data/codeset/ from its own place in the source tree.
    assert "--locked" in build and "--no-editable" not in build


def test_the_web_app_is_built_as_next_js() -> None:
    assert json.loads((ROOT / "apps/web/vercel.json").read_text())["framework"] == "nextjs"


@pytest.mark.parametrize(
    ("workflow", "needs"),
    [("sweep", ["API_URL"]), ("check-live", ["WEB_URL", "API_URL", "AI_URL"])],
)
def test_nothing_runs_until_the_owner_sets_the_live_addresses(
    workflow: str, needs: list[str]
) -> None:
    jobs = load(f".github/workflows/{workflow}.yml")["jobs"]
    for job in jobs.values():
        for name in needs:
            assert f"vars.{name} != ''" in job["if"]


def test_the_sweep_runs_on_a_schedule_and_lets_the_api_sleep() -> None:
    workflow = load(".github/workflows/sweep.yml")
    (schedule,) = workflow[True]["schedule"]  # YAML reads the key "on" as true.
    minute, hours = schedule["cron"].split()[:2]
    # Once an hour: a free service that is called every 15 minutes never sleeps.
    assert minute.isdigit() and hours == "*"
    script = workflow["jobs"]["sweep"]["steps"][0]["run"]
    assert "/internal/sweep" in script
    assert "https://" in script  # The secret is not sent in the clear.


def test_the_check_runs_on_every_commit_to_main_as_the_hosts_deploy_it() -> None:
    triggers = load(".github/workflows/check-live.yml")[True]
    assert triggers["push"] == {"branches": ["main"]}
    assert "workflow_dispatch" in triggers
