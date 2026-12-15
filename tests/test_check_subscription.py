import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "skills/deploy-foss-on-aws/scripts/check_subscription.py"
spec = importlib.util.spec_from_file_location("check_subscription", SCRIPT)
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)

AMI = "ami-0123456789abcdef0"
OPT_IN_ERR = (
    "An error occurred (OptInRequired) when calling the RunInstances operation: "
    "In order to use this AWS Marketplace product you need to accept terms and subscribe. "
    "To do so please visit https://aws.amazon.com/marketplace/pp?sku=abc123XYZ"
)
DRY_RUN_OK = (
    "An error occurred (DryRunOperation) when calling the RunInstances operation: "
    "Request would have succeeded, but DryRun flag is set."
)


def fake_runner(responses):
    calls = []

    def run(cmd):
        calls.append(cmd)
        return responses[len(calls) - 1]

    run.calls = calls
    return run


def test_alias_path_and_instance_type_for_arm64():
    run = fake_runner([(0, AMI + "\n", ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "3.2.0", "arm64", "us-east-1", runner=run)
    assert "/aws/service/marketplace/prod-abc/3.2.0" in run.calls[0]
    assert run.calls[1][run.calls[1].index("--instance-type") + 1] == "t4g.micro"
    assert "--dry-run" in run.calls[1]


def test_x86_uses_t3():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert run.calls[1][run.calls[1].index("--instance-type") + 1] == "t3.micro"


def test_subscribed():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    assert cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run) == {
        "status": "subscribed", "ami_id": AMI, "subscribe_url": None}


def test_not_subscribed_returns_url():
    run = fake_runner([(0, AMI, ""), (254, "", OPT_IN_ERR)])
    result = cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert result == {"status": "not-subscribed", "ami_id": AMI,
                      "subscribe_url": "https://aws.amazon.com/marketplace/pp?sku=abc123XYZ"}


def test_alias_missing_raises():
    run = fake_runner([(255, "", "ParameterNotFound")])
    with pytest.raises(cs.CheckError, match="alias"):
        cs.check("prod-abc", "9.9.9", "x86_64", "us-east-1", runner=run)


def test_unexpected_dry_run_error_raises():
    run = fake_runner([(0, AMI, ""), (254, "", "UnauthorizedOperation: not allowed")])
    with pytest.raises(cs.CheckError, match="UnauthorizedOperation"):
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)


def test_main_prints_json_and_exit_codes(capsys, monkeypatch):
    monkeypatch.setattr(cs, "run", fake_runner([(0, AMI, ""), (254, "", OPT_IN_ERR)]))
    rc = cs.main(["--product-code", "prod-abc", "--version", "2.8.0",
                  "--architecture", "x86_64", "--region", "us-east-1"])
    assert rc == 1
    assert json.loads(capsys.readouterr().out)["status"] == "not-subscribed"
