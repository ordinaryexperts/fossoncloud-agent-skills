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


class CheckError(Exception):
    pass


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def resolve_ami(product_code, version, region, runner):
    name = f"/aws/service/marketplace/{product_code}/{version}"
    rc, out, err = runner(["aws", "ssm", "get-parameter", "--region", region, "--name", name,
                           "--query", "Parameter.Value", "--output", "text"])
    if rc != 0 or not out.strip().startswith("ami-"):
        raise CheckError(f"could not resolve Marketplace AMI alias {name}: {err.strip() or out.strip()}")
    return out.strip()


def check(product_code, version, architecture, region, runner=None):
    runner = runner or run
    if architecture not in TEST_INSTANCE_TYPES:
        raise CheckError(f"unknown architecture {architecture!r}")
    ami = resolve_ami(product_code, version, region, runner)
    rc, out, err = runner(["aws", "ec2", "run-instances", "--dry-run", "--region", region,
                           "--image-id", ami, "--instance-type", TEST_INSTANCE_TYPES[architecture],
                           "--count", "1"])
    if "DryRunOperation" in err:
        return {"status": "subscribed", "ami_id": ami, "subscribe_url": None}
    if "OptInRequired" in err:
        m = SUBSCRIBE_URL_RE.search(err)
        return {"status": "not-subscribed", "ami_id": ami, "subscribe_url": m.group(0) if m else None}
    raise CheckError(f"unexpected dry-run result: {err.strip() or out.strip()}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--product-code", required=True, help="prod-... code from the product reference")
    p.add_argument("--version", required=True)
    p.add_argument("--architecture", required=True, choices=sorted(TEST_INSTANCE_TYPES))
    p.add_argument("--region", required=True)
    args = p.parse_args(argv)
    try:
        result = check(args.product_code, args.version, args.architecture, args.region, runner=run)
    except CheckError as e:
        print(json.dumps({"status": "error", "error": str(e)}))
        return 2
    print(json.dumps(result))
    return 0 if result["status"] == "subscribed" else 1


if __name__ == "__main__":
    sys.exit(main())
