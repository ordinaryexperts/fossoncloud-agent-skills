#!/usr/bin/env python3
"""Check whether this AWS account is subscribed to a FOSSonCloud Marketplace product.

Resolves the product's public Marketplace AMI alias, then does a dry-run
launch of it. Prints one JSON object. Exit codes: 0 subscribed,
1 not subscribed (subscribe_url says where to go), 2 error.

Uses only the AWS CLI and the Python standard library.
"""
import argparse
import json
import re
import subprocess
import sys

TEST_INSTANCE_TYPES = {"x86_64": "t3.micro", "arm64": "t4g.micro"}
SUBSCRIBE_URL_RE = re.compile(r"https://aws\.amazon\.com/marketplace/pp\?sku=[A-Za-z0-9]+")


CLI_INSTALL_URL = "https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"
CREDENTIAL_MARKERS = ("ExpiredToken", "UnrecognizedClientException", "InvalidClientTokenId",
                      "Unable to locate credentials", "Token has expired", "refresh failed",
                      "SSO session", "sso login")
PERMISSION_MARKERS = ("AccessDenied", "UnauthorizedOperation")


class CheckError(Exception):
    def __init__(self, message, kind="dry-run-unexpected"):
        super().__init__(message)
        self.kind = kind


def run(cmd):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
    except OSError as e:
        raise CheckError(f"AWS CLI ('aws') not found on PATH; install AWS CLI v2: {CLI_INSTALL_URL} ({e})",
                         kind="aws-cli-missing")
    except subprocess.TimeoutExpired:
        raise CheckError(f"timed out after 60s running: {' '.join(cmd[:3])}", kind="timeout")
    return proc.returncode, proc.stdout, proc.stderr


def classify_aws_error(text):
    """Return 'credentials', 'permission' or None for an AWS CLI error text."""
    if any(m in text for m in CREDENTIAL_MARKERS):
        return "credentials"
    if any(m in text for m in PERMISSION_MARKERS):
        return "permission"
    return None


def resolve_ami(product_code, version, region, runner):
    name = f"/aws/service/marketplace/{product_code}/{version}"
    rc, out, err = runner(["aws", "ssm", "get-parameter", "--no-cli-pager", "--region", region,
                           "--name", name, "--query", "Parameter.Value", "--output", "text"])
    if rc == 0 and out.strip().startswith("ami-"):
        return out.strip()
    detail = err.strip() or out.strip()
    if "ParameterNotFound" in detail:
        raise CheckError(f"no Marketplace AMI alias {name} in region {region}", kind="alias-not-found")
    kind = classify_aws_error(detail)
    if kind:
        raise CheckError(f"AWS CLI call failed (check credentials and permissions): {detail}", kind=kind)
    raise CheckError(f"AWS CLI call failed: {detail}", kind="aws-cli-error")


def classify_dry_run_error(detail, subnet_id):
    kind = classify_aws_error(detail)
    if kind:
        return CheckError(f"AWS CLI call failed (check credentials and permissions): {detail}", kind=kind)
    if ("VPCIdNotSpecified" in detail or "MissingInput" in detail
            or "default vpc" in detail.lower()):
        if subnet_id:
            return CheckError(f"the given subnet {subnet_id} was rejected (no default VPC fallback): {detail}",
                              kind="no-default-vpc")
        return CheckError("no default VPC in this region; rerun with "
                          f"--subnet-id <a subnet in the target VPC>: {detail}", kind="no-default-vpc")
    low = detail.lower()
    if (("InvalidParameterValue" in detail or "Unsupported" in detail)
            and "architecture" in low):
        return CheckError("the architecture may not match the AMI (try the other architecture): "
                          f"{detail}", kind="architecture-mismatch")
    if ("instance type" in low and "not supported" in low
            and "availability zone" not in low and "architecture" not in low):
        return CheckError("the instance type is not allowed for this product; rerun with the product's "
                          f"default instance type (--instance-type): {detail}",
                          kind="instance-type-not-allowed")
    return CheckError(f"unexpected dry-run result: {detail}", kind="dry-run-unexpected")


def check(product_code, version, architecture, region, runner=None, subnet_id=None, instance_type=None):
    runner = runner or run
    if not instance_type:
        if architecture not in TEST_INSTANCE_TYPES:
            raise CheckError(f"unknown architecture {architecture!r}; pass --instance-type or a valid "
                             "--architecture", kind="architecture-mismatch")
        instance_type = TEST_INSTANCE_TYPES[architecture]
    ami = resolve_ami(product_code, version, region, runner)
    cmd = ["aws", "ec2", "run-instances", "--dry-run", "--no-cli-pager", "--region", region,
           "--image-id", ami, "--instance-type", instance_type, "--count", "1"]
    if subnet_id:
        cmd += ["--subnet-id", subnet_id]
    rc, out, err = runner(cmd)
    if "DryRunOperation" in err:
        return {"status": "subscribed", "ami_id": ami, "subscribe_url": None}
    if "OptInRequired" in err:
        m = SUBSCRIBE_URL_RE.search(err)
        return {"status": "not-subscribed", "ami_id": ami, "subscribe_url": m.group(0) if m else None}
    raise classify_dry_run_error(err.strip() or out.strip(), subnet_id)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--product-code", required=True, help="prod-... code from the product reference")
    p.add_argument("--version", required=True)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--instance-type",
                       help="the product's default instance type (preferred; Marketplace AMIs only allow "
                            "the instance types on their listing)")
    group.add_argument("--architecture", choices=sorted(TEST_INSTANCE_TYPES),
                       help="fallback: dry-run with a small generic instance type for this architecture")
    p.add_argument("--region", required=True)
    p.add_argument("--subnet-id", help="subnet to use for the dry run, for accounts with no default VPC")
    args = p.parse_args(argv)
    try:
        result = check(args.product_code, args.version, args.architecture, args.region,
                       runner=run, subnet_id=args.subnet_id, instance_type=args.instance_type)
    except CheckError as e:
        print(json.dumps({"status": "error", "error_kind": e.kind, "error": str(e)}))
        return 2
    print(json.dumps(result))
    return 0 if result["status"] == "subscribed" else 1


if __name__ == "__main__":
    sys.exit(main())
