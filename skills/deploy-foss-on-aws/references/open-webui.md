# Deploy Open WebUI on AWS with FOSSonCloud

Your AI chat interface. Your AWS account. Nobody else's GPU. This guide deploys the FOSSonCloud Open WebUI stack (pattern 1.5.0, Open WebUI 0.14.3) from AWS Marketplace into your own AWS account. It is written so that an AI agent can follow it end to end; the only step a human must do is the Marketplace subscription.

Product facts:

- Product code: `prod-f4aktsgc3hur2`
- Pattern version: `1.5.0`
- Architecture: `x86_64`
- Default instance type: `g6.xlarge`
- Marketplace listing: https://aws.amazon.com/marketplace/pp/prodview-xoo23f4k7v43a
- Template URL: https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/ef919efb-675d-476d-bd0e-6f183770a36e/template.yaml
- Deploy page: https://fossoncloud.com/deploy/open-webui/

Machine-readable: [catalog.json](https://fossoncloud.com/catalog.json). Agent skill: [https://github.com/ordinaryexperts/fossoncloud-agent-skills](https://github.com/ordinaryexperts/fossoncloud-agent-skills). Source: [https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-open-webui](https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-open-webui).

## Why this stack

Deploy Open WebUI with vLLM for GPU-accelerated LLM inference. Includes VPC, ALB, Auto Scaling Group, Route 53 DNS, CloudWatch logging, and persistent EBS storage with automated backups.

Compared with installing Open WebUI by hand on one EC2 instance, this stack gives you HTTPS through a load balancer, scheduled AWS Backup snapshots of the data volume, an Auto Scaling group that replaces failed instances, and a tested upgrade path for every release.

Estimated AWS infrastructure cost: about $660/month at default sizes (1 g6.xlarge GPU EC2 instance (NVIDIA L4), 200 GB gp3 EBS (100 GB root + 100 GB data), 1 NAT gateway, 1 ALB, 3 public IPv4 addresses), plus the Marketplace software fee shown on the [listing](https://aws.amazon.com/marketplace/pp/prodview-xoo23f4k7v43a).

## 1. Preflight

Prerequisites:

- A Route 53 public hosted zone for the domain the site will use.
- An ACM certificate in the deployment region covering the site hostname.
- The default instance type is a GPU instance (`g6.xlarge`, 4 vCPUs). Many accounts have a quota of 0 for GPU instances, so check the "Running On-Demand G and VT instances" quota (code `L-DB2E81BA`) is at least 4 before deploying: `aws service-quotas get-service-quota --service-code ec2 --quota-code L-DB2E81BA`. If it is lower, request an increase and wait for approval first.
- If stack creation fails with `InsufficientInstanceCapacity`, AWS has no free `g6.xlarge` capacity in that Availability Zone right now; retry later or in another region.

```bash
aws sts get-caller-identity                     # credentials work
export AWS_REGION=us-east-1                     # or the region you want
# the domain of your Route 53 public hosted zone
DOMAIN=example.com
# the hostname the site will use, inside that domain
SITE_HOSTNAME=open-webui.example.com
# Exact match on a public zone (empty output means there is no such zone):
aws route53 list-hosted-zones-by-name --dns-name "$DOMAIN" --query "HostedZones[?Name=='$DOMAIN.' && Config.PrivateZone==\`false\`].Id" --output text
# No hosted zone for the domain? Create one, then point the registrar's NS records at the name servers it returns:
aws route53 create-hosted-zone --name "$DOMAIN" --caller-reference "$(date +%s)" --query 'DelegationSet.NameServers'
```

No certificate yet? Request one with DNS validation and wait for it. If you already have one, set `CERT_ARN` to its ARN instead.

```bash
CERT_ARN=$(aws acm request-certificate --domain-name "$SITE_HOSTNAME" --validation-method DNS --query CertificateArn --output text)
aws acm describe-certificate --certificate-arn "$CERT_ARN" --query 'Certificate.DomainValidationOptions[].ResourceRecord'   # the record can take a few seconds to appear; retry if it is empty
# Create each distinct validation CNAME in the hosted zone (a name and its wildcard share one; use UPSERT), then:
aws acm wait certificate-validated --certificate-arn "$CERT_ARN"
```

## 2. Subscribe (the one human step)

The AWS account must be subscribed to the product before the stack can launch its AMI. If you have the FOSSonCloud agent skill, use its check:

```bash
python3 scripts/check_subscription.py --product-code prod-f4aktsgc3hur2 --version 1.5.0 --instance-type g6.xlarge --region "$AWS_REGION"
```

Without the skill, run the same check by hand. Use the product's default instance type: Marketplace products only allow the instance types on the listing.

```bash
AMI=$(aws ssm get-parameter --name /aws/service/marketplace/prod-f4aktsgc3hur2/1.5.0 --query Parameter.Value --output text)
aws ec2 run-instances --dry-run --image-id "$AMI" --instance-type g6.xlarge --count 1
```

- `DryRunOperation`: subscribed; continue.
- `OptInRequired`: not subscribed. A person must open https://aws.amazon.com/marketplace/pp/prodview-xoo23f4k7v43a (or the `pp?sku=` link in the error), choose **Continue to Subscribe**, and accept the terms. Then run the check again.
- Any other error: stop and report it.

## 3. Deploy

Required parameters:

- `DnsRoute53HostedZoneName`: Required: Route 53 Hosted Zone name in which a DNS record will be created by this template. Must already exist and be the domain part of the Hostname parameter, without trailing dot. E.G. 'internal.mycompany.com'
- `DnsHostname`: Required: The hostname to access the service. E.G. 'app.internal.mycompany.com'. Must be within the Hosted Zone specified.
- `AlbCertificateArn`: Required: Specify the ARN of a ACM Certificate to configure HTTPS.
- `AlbIngressCidr`: Required: VPC IPv4 CIDR block to restrict access to ALB. Set to '0.0.0.0/0' to allow all access, or set to 'X.X.X.X/32' to restrict to one IP (replace Xs with your IP), or set to another CIDR range. `0.0.0.0/0` allows everyone; narrow it to restrict access.

The other 27 parameters have defaults; see the template for optional settings such as instance sizes or an existing VPC.

Set a shell variable for each required parameter (`CERT_ARN`, `DOMAIN` and `SITE_HOSTNAME` come from Preflight):

```bash
DNS_ROUTE53_HOSTED_ZONE_NAME="$DOMAIN"
DNS_HOSTNAME="$SITE_HOSTNAME"
ALB_CERTIFICATE_ARN="$CERT_ARN"
ALB_INGRESS_CIDR="0.0.0.0/0"
```

```bash
aws cloudformation create-stack --stack-name open-webui \
  --template-url https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/ef919efb-675d-476d-bd0e-6f183770a36e/template.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameters \
    ParameterKey=DnsRoute53HostedZoneName,ParameterValue="$DNS_ROUTE53_HOSTED_ZONE_NAME" \
    ParameterKey=DnsHostname,ParameterValue="$DNS_HOSTNAME" \
    ParameterKey=AlbCertificateArn,ParameterValue="$ALB_CERTIFICATE_ARN" \
    ParameterKey=AlbIngressCidr,ParameterValue="$ALB_INGRESS_CIDR"
```

Terraform alternative:

```hcl
module "open_webui" {
  source = "github.com/ordinaryexperts/terraform-aws-marketplace-oe-patterns-open-webui?ref=1.5.0"

  stack_name = "open-webui"
  dns_route53_hosted_zone_name = "<DnsRoute53HostedZoneName>"
  dns_hostname = "<DnsHostname>"
  alb_certificate_arn = "<AlbCertificateArn>"
  alb_ingress_cidr = "<AlbIngressCidr>"
}
```

## 4. Wait and verify

Creation takes about 20 minutes. The waiter gives up after 60 minutes; if it times out while the stack is still CREATE_IN_PROGRESS, run it again.

```bash
aws cloudformation wait stack-create-complete --stack-name open-webui
aws cloudformation describe-stacks --stack-name open-webui --query 'Stacks[0].Outputs' --output table
```

Stack outputs:

- `VpcIdOutput`: The ID of the VPC.
- `VpcPrivateSubnet1IdOutput`: The ID of the first private VPC subnet.
- `VpcPrivateSubnet2IdOutput`: The ID of the second private VPC subnet.
- `VpcPublicSubnet1IdOutput`: The ID of the first public VPC subnet.
- `VpcPublicSubnet2IdOutput`: The ID of the second public VPC subnet.
- `DnsSiteUrlOutput`: The URL Endpoint
- `AsgDataVolumeBackupVaultArnOutput`: The data volume AWS Backup Vault ARN
- `InstanceRoleArn`: IAM role ARN of the EC2 instance. Use as the trusted principal when granting this deployment read access to another AWS account.

Open the URL in `DnsSiteUrlOutput`. The site should respond over HTTPS (`curl -sI "https://$SITE_HOSTNAME/"` returns 200 or a redirect). If creation fails, read the first `CREATE_FAILED` event:

```bash
aws cloudformation describe-stack-events --stack-name open-webui --query "StackEvents[?ResourceStatus=='CREATE_FAILED'] | [-1]"
```

## 5. First login

```text
Access Open WebUI at https://<DnsHostname>. Sign in as admin@<DnsRoute53HostedZoneName> (or the email key of the AdminArn secret) with the password from Secrets Manager secret <AdminArn> or <AdminSecret>. Sign-up is off: add users in Admin Panel > Users, or enable sign-up in Admin Panel > Settings > General (new users are pending until approved). API keys: enable them in Admin Panel > Settings > General, sign in again (a key needs a sign-in in the last 5 minutes), then create one in Settings > Account. A stack created before 1.5.0 keeps its existing admin and does not use this secret. Troubleshooting: CloudWatch Logs, or /var/log/vllm.log on the instance.
```

The stack creates the Open WebUI admin account at first boot, before the site is reachable, so there is no create-admin or sign-up step (since pattern 1.5.0). The email is `admin@<DnsRoute53HostedZoneName>` and the password is the `password` key of the Secrets Manager secret `<stack name>/admin/secret` (`open-webui/admin/secret` with the stack name in this guide), or of the `AdminArn` secret if you set one. Tell the user to open that secret in the Secrets Manager console to see the password; do not read it yourself (no `get-secret-value`).

Do not retrieve secret values yourself. Open the secret in the AWS Secrets Manager console, or reference it at runtime with a `{{resolve:secretsmanager:...}}` dynamic reference, without printing it.

## 6. Remove

```bash
aws cloudformation delete-stack --stack-name open-webui
aws cloudformation wait stack-delete-complete --stack-name open-webui
```

After deletion, these resources are left behind; delete them yourself when you no longer need them:

- `AsgAppLogGroup` (`AWS::Logs::LogGroup`): kept
- `AsgSystemLogGroup` (`AWS::Logs::LogGroup`): kept
- `AsgDataVolumeBackupVault` (`AWS::Backup::BackupVault`): kept
- `AsgDataVolume` (`AWS::EC2::Volume`): deleted, but a final snapshot is kept (it costs money until you delete it)
