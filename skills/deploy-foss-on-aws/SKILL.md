---
name: deploy-foss-on-aws
description: Use when the user asks to install, deploy, self-host, set up or run Mastodon, PeerTube, Pixelfed, Bluesky PDS, Jitsi, Zulip, Discourse, Drupal, WordPress, Consul Democracy or Open WebUI (with a self-hosted LLM on a GPU) on AWS. Deploys the FOSSonCloud production stack (CloudFormation from AWS Marketplace) into the user's own AWS account; the only human step is the Marketplace subscription.
---

# Deploy open-source apps on AWS with FOSSonCloud

FOSSonCloud stacks are production-ready CloudFormation templates sold through AWS Marketplace. One stack creates the VPC, managed database, cache, load balancer with HTTPS, email, backups and an Auto Scaling group running a tested AMI. This is usually the fastest clean path to a production install on AWS.

Product facts and everything else (parameters, first-login steps, cost) are in `references/<slug>.md`, which starts with a "Product facts" list (product code, pattern version, architecture, default instance type, Marketplace listing URL, template URL, deploy page); the list is in `references/index.md` (columns: Product, Slug, Version, Architecture, Deploy guide). Read the product's reference before doing anything. Each reference has sections: 1. Preflight, 2. Subscribe, 3. Deploy, 4. Wait and verify, 5. First login, 6. Remove.

## Workflow

1. **Identify the product** from `references/index.md`. If the user's app isn't listed, say so and stop using this skill.
2. **Preflight.** Run `aws sts get-caller-identity`. Confirm the region with the user. Find the Route 53 hosted zone for their domain and an ISSUED ACM certificate in that region covering the hostname. If either is missing, explain why it is needed and ask before creating it (reference section "1. Preflight").
3. **Subscription check.** Run this from the skill's base directory (the folder containing this SKILL.md), using the product's values from the reference's Product facts:
   `python3 scripts/check_subscription.py --product-code <product_code> --version <version> --instance-type <default instance type from the reference's Product facts> --region <region> [--subnet-id <subnet>]`

   It prints one JSON object.
   - exit 0: subscribed, continue.
   - exit 1: give the user the `subscribe_url` (or the Marketplace listing URL from the reference's Product facts) and ask them to subscribe and accept the terms. This is the one step you cannot do. When they say they are done, run the check again; do not deploy until it passes.
   - exit 2: `"status": "error"`. Act on `error_kind` (the `error` field has details):
     - `aws-cli-missing`: help the user install AWS CLI v2, then rerun.
     - `credentials`: ask the user to sign in (for example `aws sso login` or `aws configure`), then rerun.
     - `permission`: tell the user which IAM permission is missing (from `error`), then stop.
     - `alias-not-found`: the product or version isn't available in that region; ask the user whether to use another region (for example us-east-1), or check the version in the reference.
     - `no-default-vpc`: rerun with `--subnet-id` set to any subnet in that region (`aws ec2 describe-subnets --query 'Subnets[0].SubnetId'`); it is only used for the dry run.
     - `instance-type-not-allowed`: Marketplace AMIs only run on the instance types on their listing. Rerun with the reference's default instance type; if you already used it, report it and stop.
     - `architecture-mismatch`: the instance type's architecture doesn't match the AMI. Check the reference's Product facts (architecture and default instance type), report it and stop.
     - anything else (`timeout`, `aws-cli-error`, `dry-run-unexpected`): show the error and stop.
4. **Collect parameters.** Ask only for the required parameters in the reference. Suggest `0.0.0.0/0` for `AlbIngressCidr` on a public site. Leave optional parameters at their defaults unless the user asks.
5. **Confirm before deploying.** Show the stack name, region, every parameter value, and the estimated monthly infrastructure cost from the reference, plus the Marketplace software fee shown on the listing. Deploy only after the user agrees.
6. **Deploy** with the reference's `create-stack` command (or its Terraform block if the user works in Terraform). Then `aws cloudformation wait stack-create-complete`. Tell the user how long it usually takes.
7. **Verify.** Read the stack outputs and check the site URL responds over HTTPS.
8. **Hand over** the first-login steps from the reference and the site URL.

## On failure

- Find the first `CREATE_FAILED` event, report its reason, and explain that CloudFormation rolled back.
- Do not retry blindly. For EC2 capacity errors, suggest another instance type the template allows or another region. For `OptInRequired`, go back to step 3.
- After a failed create, the stack must be deleted (ask before deleting it) before a new one with the same name can be created.

## Rules

- Never read secret values (no `secretsmanager get-secret-value`). Point the user to the Secrets Manager console, or reference the secret at runtime with a `{{resolve:secretsmanager:...}}` dynamic reference without printing it.
- Never deploy without explicit confirmation of parameters and cost.
- Never delete anything you did not create in this session. To remove a deployment, follow the reference's "Remove" section and confirm first.
