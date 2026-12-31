# Deploy Bluesky PDS on AWS with FOSSonCloud

Your identity. Your AWS account. Nobody else's PDS. This guide deploys the FOSSonCloud Bluesky PDS stack (pattern 2.3.1, Bluesky PDS 0.4.7001) from AWS Marketplace into your own AWS account. It is written so that an AI agent can follow it end to end; the only step a human must do is the Marketplace subscription.

Product facts:

- Product code: `prod-ufpvcz32f2pdq`
- Pattern version: `2.3.1`
- Architecture: `arm64`
- Default instance type: `t4g.small`
- Marketplace listing: https://aws.amazon.com/marketplace/pp/prodview-i2neneoxrdcko
- Template URL: https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/38e8ed9a-e951-4c81-84d7-cc604cb87846/template.yaml
- Deploy page: https://fossoncloud.com/deploy/bluesky-pds/

Machine-readable: [catalog.json](https://fossoncloud.com/catalog.json). Agent skill: [https://github.com/ordinaryexperts/fossoncloud-agent-skills](https://github.com/ordinaryexperts/fossoncloud-agent-skills). Source: [https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-blueskypds](https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-blueskypds).

## Why this stack

Deploy a production-ready Bluesky PDS (Personal Data Server) on AWS with this CloudFormation template and custom AMI. Provisions VPC, Auto Scaling Group with persistent EBS data volume, ALB, SES, and Route53.

Compared with installing Bluesky PDS by hand on one EC2 instance, this stack gives you HTTPS through a load balancer, email through Amazon SES, scheduled AWS Backup snapshots of the data volume, an Auto Scaling group that replaces failed instances, and a tested upgrade path for every release.

Estimated AWS infrastructure cost: about $80/month at default sizes (1 t4g.small EC2 instance, 120 GB gp3 EBS (20 GB root + 100 GB data), 1 NAT gateway, 1 ALB, 3 public IPv4 addresses), plus the Marketplace software fee shown on the [listing](https://aws.amazon.com/marketplace/pp/prodview-i2neneoxrdcko).

## 1. Preflight

Prerequisites:

- A Route 53 public hosted zone for the domain the site will use.
- An ACM certificate in the deployment region covering the site hostname.
- The ACM certificate must cover both `DnsHostname` and `*.DnsHostname` (for example `pds.example.com` and `*.pds.example.com`): the stack points a wildcard record at the ALB because user handles are served as subdomains of the PDS hostname.
- Amazon SES: the stack can set up the sending domain (`SesCreateDomainIdentity`); accounts still in the SES sandbox can only email verified addresses until production access is requested.

```bash
aws sts get-caller-identity                     # credentials work
export AWS_REGION=us-east-1                     # or the region you want
# the domain of your Route 53 public hosted zone
DOMAIN=example.com
# the hostname the site will use, inside that domain
SITE_HOSTNAME=blueskypds.example.com
# Exact match on a public zone (empty output means there is no such zone):
aws route53 list-hosted-zones-by-name --dns-name "$DOMAIN" --query "HostedZones[?Name=='$DOMAIN.' && Config.PrivateZone==\`false\`].Id" --output text
# No hosted zone for the domain? Create one, then point the registrar's NS records at the name servers it returns:
aws route53 create-hosted-zone --name "$DOMAIN" --caller-reference "$(date +%s)" --query 'DelegationSet.NameServers'
```

No certificate yet? Request one with DNS validation and wait for it. If you already have one, set `CERT_ARN` to its ARN instead.

```bash
CERT_ARN=$(aws acm request-certificate --domain-name "$SITE_HOSTNAME" --subject-alternative-names "*.$SITE_HOSTNAME" --validation-method DNS --query CertificateArn --output text)
aws acm describe-certificate --certificate-arn "$CERT_ARN" --query 'Certificate.DomainValidationOptions[].ResourceRecord'   # the record can take a few seconds to appear; retry if it is empty
# Create each distinct validation CNAME in the hosted zone (a name and its wildcard share one; use UPSERT), then:
aws acm wait certificate-validated --certificate-arn "$CERT_ARN"
```

## 2. Subscribe (the one human step)

The AWS account must be subscribed to the product before the stack can launch its AMI. If you have the FOSSonCloud agent skill, use its check:

```bash
python3 scripts/check_subscription.py --product-code prod-ufpvcz32f2pdq --version 2.3.1 --instance-type t4g.small --region "$AWS_REGION"
```

Without the skill, run the same check by hand. Use the product's default instance type: Marketplace products only allow the instance types on the listing.

```bash
AMI=$(aws ssm get-parameter --name /aws/service/marketplace/prod-ufpvcz32f2pdq/2.3.1 --query Parameter.Value --output text)
aws ec2 run-instances --dry-run --image-id "$AMI" --instance-type t4g.small --count 1
```

- `DryRunOperation`: subscribed; continue.
- `OptInRequired`: not subscribed. A person must open https://aws.amazon.com/marketplace/pp/prodview-i2neneoxrdcko (or the `pp?sku=` link in the error), choose **Continue to Subscribe**, and accept the terms. Then run the check again.
- Any other error: stop and report it.

## 3. Deploy

Required parameters:

- `DnsRoute53HostedZoneName`: Required: Route 53 Hosted Zone name in which a DNS record will be created by this template. Must already exist and be the domain part of the Hostname parameter, without trailing dot. E.G. 'internal.mycompany.com'
- `DnsHostname`: Required: The hostname to access the service. E.G. 'app.internal.mycompany.com'. Must be within the Hosted Zone specified.
- `AlbCertificateArn`: Required: Specify the ARN of a ACM Certificate to configure HTTPS.
- `AlbIngressCidr`: Required: VPC IPv4 CIDR block to restrict access to ALB. Set to '0.0.0.0/0' to allow all access, or set to 'X.X.X.X/32' to restrict to one IP (replace Xs with your IP), or set to another CIDR range. `0.0.0.0/0` allows everyone; narrow it to restrict access.

The other 24 parameters have defaults; see the template for optional settings such as instance sizes or an existing VPC.

Set a shell variable for each required parameter (`CERT_ARN`, `DOMAIN` and `SITE_HOSTNAME` come from Preflight):

```bash
DNS_ROUTE53_HOSTED_ZONE_NAME="$DOMAIN"
DNS_HOSTNAME="$SITE_HOSTNAME"
ALB_CERTIFICATE_ARN="$CERT_ARN"
ALB_INGRESS_CIDR="0.0.0.0/0"
```

```bash
aws cloudformation create-stack --stack-name blueskypds \
  --template-url https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/38e8ed9a-e951-4c81-84d7-cc604cb87846/template.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameters \
    ParameterKey=DnsRoute53HostedZoneName,ParameterValue="$DNS_ROUTE53_HOSTED_ZONE_NAME" \
    ParameterKey=DnsHostname,ParameterValue="$DNS_HOSTNAME" \
    ParameterKey=AlbCertificateArn,ParameterValue="$ALB_CERTIFICATE_ARN" \
    ParameterKey=AlbIngressCidr,ParameterValue="$ALB_INGRESS_CIDR"
```

Terraform alternative:

```hcl
module "blueskypds" {
  source = "github.com/ordinaryexperts/terraform-aws-marketplace-oe-patterns-blueskypds?ref=2.3.1"

  stack_name = "blueskypds"
  dns_route53_hosted_zone_name = "<DnsRoute53HostedZoneName>"
  dns_hostname = "<DnsHostname>"
  alb_certificate_arn = "<AlbCertificateArn>"
  alb_ingress_cidr = "<AlbIngressCidr>"
}
```

## 4. Wait and verify

Creation takes about 10 minutes. The waiter gives up after 60 minutes; if it times out while the stack is still CREATE_IN_PROGRESS, run it again.

```bash
aws cloudformation wait stack-create-complete --stack-name blueskypds
aws cloudformation describe-stacks --stack-name blueskypds --query 'Stacks[0].Outputs' --output table
```

Stack outputs:

- `VpcIdOutput`: The ID of the VPC.
- `VpcPrivateSubnet1IdOutput`: The ID of the first private VPC subnet.
- `VpcPrivateSubnet2IdOutput`: The ID of the second private VPC subnet.
- `VpcPublicSubnet1IdOutput`: The ID of the first public VPC subnet.
- `VpcPublicSubnet2IdOutput`: The ID of the second public VPC subnet.
- `DnsSiteUrlOutput`: The URL Endpoint
- `NotificationTopicArnOutput`: The notification topic ARN
- `AsgDataVolumeBackupVaultArnOutput`: The data volume AWS Backup Vault ARN

Open the URL in `DnsSiteUrlOutput`. The site should respond over HTTPS (`curl -sI "https://$SITE_HOSTNAME/"` returns 200 or a redirect). If creation fails, read the first `CREATE_FAILED` event:

```bash
aws cloudformation describe-stack-events --stack-name blueskypds --query "StackEvents[?ResourceStatus=='CREATE_FAILED'] | [-1]"
```

## 5. First login

```text
To create an initial user, log into the EC2 instance using SSM Session Manager, then run the following (replace the handle and email; the handle must end in the PDS hostname):

sudo docker exec pds goat pds admin account create --handle alice.<hostname> --email alice@example.com --password <password>

To create an invite code for a user signing up from the Bluesky app instead:

sudo docker exec pds goat pds admin create-invites

The PDS asks the relays in PDS_CRAWLERS to crawl it whenever its repos change. To ask the Bluesky relay again by hand:

sudo docker exec pds goat relay host request-crawl <hostname>

For more information, see the GitHub repository:

https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-blueskypds
```

Do not retrieve secret values yourself. Open the secret in the AWS Secrets Manager console, or reference it at runtime with a `{{resolve:secretsmanager:...}}` dynamic reference, without printing it.

## 6. Remove

```bash
aws cloudformation delete-stack --stack-name blueskypds
aws cloudformation wait stack-delete-complete --stack-name blueskypds
```

After deletion, these resources are left behind; delete them yourself when you no longer need them:

- `AsgAppLogGroup` (`AWS::Logs::LogGroup`): kept
- `AsgSystemLogGroup` (`AWS::Logs::LogGroup`): kept
- `AsgDataVolumeBackupVault` (`AWS::Backup::BackupVault`): kept
- `AsgDataVolume` (`AWS::EC2::Volume`): deleted, but a final snapshot is kept (it costs money until you delete it)
- Secrets Manager secret `blueskypds/instance/credentials`: created during deployment by a Lambda function, outside CloudFormation, so deleting the stack does not remove it. Delete it with `aws secretsmanager delete-secret --secret-id blueskypds/instance/credentials`
