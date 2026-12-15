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
    run = fake_runner([(254, "", "An error occurred (ParameterNotFound) when calling GetParameter")])
    with pytest.raises(cs.CheckError, match="no Marketplace AMI alias") as ei:
        cs.check("prod-abc", "9.9.9", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "alias-not-found"
    assert "us-east-1" in str(ei.value)


def test_unexpected_dry_run_error_raises():
    run = fake_runner([(0, AMI, ""), (254, "", "UnauthorizedOperation: not allowed")])
    with pytest.raises(cs.CheckError, match="UnauthorizedOperation") as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "permission"


def test_main_prints_json_and_exit_codes(capsys, monkeypatch):
    monkeypatch.setattr(cs, "run", fake_runner([(0, AMI, ""), (254, "", OPT_IN_ERR)]))
    rc = cs.main(["--product-code", "prod-abc", "--version", "2.8.0",
                  "--architecture", "x86_64", "--region", "us-east-1"])
    assert rc == 1
    assert json.loads(capsys.readouterr().out)["status"] == "not-subscribed"


ARGS = ["--product-code", "prod-abc", "--version", "2.8.0",
        "--architecture", "x86_64", "--region", "us-east-1"]


def test_main_exit_0_when_subscribed(capsys, monkeypatch):
    monkeypatch.setattr(cs, "run", fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)]))
    assert cs.main(ARGS) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "subscribed"


def test_main_exit_2_on_error(capsys, monkeypatch):
    monkeypatch.setattr(cs, "run", fake_runner([(254, "", "ParameterNotFound")]))
    assert cs.main(ARGS) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "error"
    assert out["error_kind"] == "alias-not-found"


def test_main_missing_cli_exits_2(capsys, monkeypatch):
    def boom(cmd):
        raise cs.CheckError("AWS CLI ('aws') not found on PATH", kind="aws-cli-missing")
    monkeypatch.setattr(cs, "run", boom)
    assert cs.main(ARGS) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "error" and out["error_kind"] == "aws-cli-missing"


def test_run_missing_cli(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(cs.CheckError, match="not found on PATH") as ei:
        cs.run(["aws", "--version"])
    assert ei.value.kind == "aws-cli-missing"
    assert "install AWS CLI v2: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html" in str(ei.value)


def test_run_timeout(monkeypatch):
    import subprocess

    def fake_subprocess_run(cmd, **kw):
        assert kw["stdin"] == subprocess.DEVNULL
        assert kw["timeout"] == 60
        raise subprocess.TimeoutExpired(cmd, 60)
    monkeypatch.setattr(cs.subprocess, "run", fake_subprocess_run)
    with pytest.raises(cs.CheckError) as ei:
        cs.run(["aws", "x"])
    assert ei.value.kind == "timeout"


def test_run_other_oserror(monkeypatch):
    def fake_subprocess_run(cmd, **kw):
        raise PermissionError("denied")
    monkeypatch.setattr(cs.subprocess, "run", fake_subprocess_run)
    with pytest.raises(cs.CheckError) as ei:
        cs.run(["aws", "x"])
    assert ei.value.kind == "aws-cli-missing"


def test_no_cli_pager_on_both_commands():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert all("--no-cli-pager" in c for c in run.calls)


@pytest.mark.parametrize("err", [
    "An error occurred (ExpiredToken) when calling the GetParameter operation",
    "An error occurred (UnrecognizedClientException): The security token is invalid",
    "An error occurred (InvalidClientTokenId)",
    "Unable to locate credentials. You can configure credentials by running",
    "Error when retrieving token from sso: Token has expired and refresh failed",
])
def test_ssm_credential_failures(err):
    run = fake_runner([(255, "", err)])
    with pytest.raises(cs.CheckError, match="check credentials and permissions") as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "credentials"


def test_ssm_access_denied_is_permission():
    run = fake_runner([(254, "", "An error occurred (AccessDeniedException) when calling GetParameter")])
    with pytest.raises(cs.CheckError, match="check credentials and permissions") as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "permission"


def test_dry_run_credentials_kind():
    run = fake_runner([(0, AMI, ""), (254, "", "An error occurred (ExpiredToken)")])
    with pytest.raises(cs.CheckError) as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "credentials"


def test_unknown_dry_run_error_kind():
    run = fake_runner([(0, AMI, ""), (254, "", "something weird")])
    with pytest.raises(cs.CheckError) as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "dry-run-unexpected"


def test_subnet_id_passed_through():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run, subnet_id="subnet-123")
    cmd = run.calls[1]
    assert cmd[cmd.index("--subnet-id") + 1] == "subnet-123"


def test_no_subnet_id_by_default():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert "--subnet-id" not in run.calls[1]


@pytest.mark.parametrize("err", [
    "An error occurred (VPCIdNotSpecified) when calling the RunInstances operation: No default VPC for this user",
    "An error occurred (MissingInput) when calling the RunInstances operation: Insufficient parameters",
    "There is no default VPC in this region",
])
def test_no_default_vpc(err):
    run = fake_runner([(0, AMI, ""), (254, "", err)])
    with pytest.raises(cs.CheckError, match=r"--subnet-id <a subnet in the target VPC>") as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "no-default-vpc"


@pytest.mark.parametrize("err", [
    "An error occurred (InvalidParameterValue) when calling RunInstances: The architecture 'x86_64' of the specified instance type does not match the architecture 'arm64' of the specified AMI.",
    "An error occurred (Unsupported) when calling RunInstances: Unsupported architecture for the requested instance type",
])
def test_architecture_mismatch(err):
    run = fake_runner([(0, AMI, ""), (254, "", err)])
    with pytest.raises(cs.CheckError, match="architecture may not match the AMI") as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "architecture-mismatch"


def test_not_subscribed_without_url():
    run = fake_runner([(0, AMI, ""), (254, "", "An error occurred (OptInRequired): subscribe please")])
    result = cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert result["status"] == "not-subscribed" and result["subscribe_url"] is None


def test_main_subnet_arg(monkeypatch, capsys):
    r = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    monkeypatch.setattr(cs, "run", r)
    assert cs.main(ARGS + ["--subnet-id", "subnet-9"]) == 0
    assert "subnet-9" in r.calls[1]


def test_az_instance_type_error_is_not_architecture_mismatch():
    err = ("An error occurred (Unsupported) when calling RunInstances: Your requested instance type "
           "(t3.micro) is not supported in your requested Availability Zone (us-east-1e).")
    run = fake_runner([(0, AMI, ""), (254, "", err)])
    with pytest.raises(cs.CheckError) as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "dry-run-unexpected"
    assert "Availability Zone" in str(ei.value)


@pytest.mark.parametrize("err", [
    "An error occurred (EndpointConnectionError): Could not connect to the endpoint URL",
    "An error occurred (ThrottlingException) when calling GetParameter: Rate exceeded",
])
def test_unrecognized_ssm_failure_is_neutral(err):
    run = fake_runner([(255, "", err)])
    with pytest.raises(cs.CheckError) as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "aws-cli-error"
    assert str(ei.value) == f"AWS CLI call failed: {err}"
    assert "credentials" not in str(ei.value)


def test_no_default_vpc_with_subnet_given_does_not_suggest_subnet_flag():
    err = "An error occurred (InvalidSubnetID.NotFound): The subnet ID 'subnet-9' does not exist; MissingInput"
    run = fake_runner([(0, AMI, ""), (254, "", err)])
    with pytest.raises(cs.CheckError) as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run, subnet_id="subnet-9")
    assert ei.value.kind == "no-default-vpc"
    assert "rerun with" not in str(ei.value)
    assert "subnet-9" in str(ei.value) and "rejected" in str(ei.value)
    assert err in str(ei.value)


def test_explicit_instance_type_used_without_architecture():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "2.8.0", None, "us-east-1", runner=run, instance_type="m6g.large")
    cmd = run.calls[1]
    assert cmd[cmd.index("--instance-type") + 1] == "m6g.large"


def test_explicit_instance_type_wins_over_architecture():
    run = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run, instance_type="m6i.large")
    cmd = run.calls[1]
    assert cmd[cmd.index("--instance-type") + 1] == "m6i.large"


def test_no_architecture_and_no_instance_type_raises():
    with pytest.raises(cs.CheckError):
        cs.check("prod-abc", "2.8.0", None, "us-east-1", runner=fake_runner([]))


def test_main_instance_type_arg(monkeypatch, capsys):
    r = fake_runner([(0, AMI, ""), (254, "", DRY_RUN_OK)])
    monkeypatch.setattr(cs, "run", r)
    rc = cs.main(["--product-code", "prod-abc", "--version", "2.8.0",
                  "--instance-type", "m6g.large", "--region", "us-east-1"])
    assert rc == 0
    assert "m6g.large" in r.calls[1]


def test_main_requires_instance_type_or_architecture(capsys):
    with pytest.raises(SystemExit) as ei:
        cs.main(["--product-code", "prod-abc", "--version", "2.8.0", "--region", "us-east-1"])
    assert ei.value.code == 2


def test_main_rejects_both_instance_type_and_architecture(capsys):
    with pytest.raises(SystemExit) as ei:
        cs.main(ARGS + ["--instance-type", "m6g.large"])
    assert ei.value.code == 2


@pytest.mark.parametrize("err", [
    "An error occurred (Unsupported) when calling RunInstances: The instance type 't3.micro' is not supported for this product.",
    "An error occurred (InvalidParameterValue) when calling RunInstances: Your requested instance type (t3.micro) is not supported for this AWS Marketplace product.",
])
def test_instance_type_not_allowed(err):
    run = fake_runner([(0, AMI, ""), (254, "", err)])
    with pytest.raises(cs.CheckError, match="default instance type") as ei:
        cs.check("prod-abc", "2.8.0", "x86_64", "us-east-1", runner=run)
    assert ei.value.kind == "instance-type-not-allowed"
