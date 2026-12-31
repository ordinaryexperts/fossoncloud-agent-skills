# Deploy WordPress on AWS with FOSSonCloud

Your site. Your AWS account. Nobody else's hosting bill. This guide deploys the FOSSonCloud WordPress stack (pattern 3.2.2, WordPress 7.2) from AWS Marketplace into your own AWS account. It is written so that an AI agent can follow it end to end; the only step a human must do is the Marketplace subscription.

Product facts:

- Product code: `prod-ly4654uf5os44`
- Pattern version: `3.2.2`
- Architecture: `x86_64`
- Default instance type: `m5.large`
- Marketplace listing: https://aws.amazon.com/marketplace/pp/prodview-wyldglsnvhyta
- Template URL: https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/93dc9a6f-6b6d-4ab1-a575-67478b7a69a8/template.yaml
- Deploy page: https://fossoncloud.com/deploy/wordpress/

Machine-readable: [catalog.json](https://fossoncloud.com/catalog.json). Agent skill: [https://github.com/ordinaryexperts/fossoncloud-agent-skills](https://github.com/ordinaryexperts/fossoncloud-agent-skills). Source: [https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-wordpress](https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-wordpress).

## Why this stack

Deploy a production-ready WordPress site on AWS with this CloudFormation template and custom AMI. Provisions VPC, ALB, Auto Scaling Group, Aurora MySQL 8.0, EFS, SES, and Route53 - with optional SFTP via NLB.

Compared with installing WordPress by hand on one EC2 instance, this stack gives you a managed database with automated backups, HTTPS through a load balancer, email through Amazon SES, an Auto Scaling group that replaces failed instances, shared file storage, and a tested upgrade path for every release.

Estimated AWS infrastructure cost: about $190/month at default sizes (1 m5.large EC2 instance, 40 GB gp3 root EBS, 1 db.t4g.medium Aurora MySQL instance, EFS (usage-based, not counted), 1 NAT gateway, 1 ALB, 3 public IPv4 addresses (the SFTP NLB is off by default)), plus the Marketplace software fee shown on the [listing](https://aws.amazon.com/marketplace/pp/prodview-wyldglsnvhyta).

## 1. Preflight

Prerequisites:

- A Route 53 public hosted zone for the domain the site will use.
- An ACM certificate in the deployment region covering the site hostname.
- `SftpIngressCidr` must be set even though SFTP is off by default (`EnableSftp` is `false`); it is only applied when `EnableSftp` is `true`, which also needs `AsgKeyName`.
- Amazon SES: the stack can set up the sending domain (`SesCreateDomainIdentity`); accounts still in the SES sandbox can only email verified addresses until production access is requested.

```bash
aws sts get-caller-identity                     # credentials work
export AWS_REGION=us-east-1                     # or the region you want
# the domain of your Route 53 public hosted zone
DOMAIN=example.com
# the hostname the site will use, inside that domain
SITE_HOSTNAME=wordpress.example.com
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
python3 scripts/check_subscription.py --product-code prod-ly4654uf5os44 --version 3.2.2 --instance-type m5.large --region "$AWS_REGION"
```

Without the skill, run the same check by hand. Use the product's default instance type: Marketplace products only allow the instance types on the listing.

```bash
AMI=$(aws ssm get-parameter --name /aws/service/marketplace/prod-ly4654uf5os44/3.2.2 --query Parameter.Value --output text)
aws ec2 run-instances --dry-run --image-id "$AMI" --instance-type m5.large --count 1
```

- `DryRunOperation`: subscribed; continue.
- `OptInRequired`: not subscribed. A person must open https://aws.amazon.com/marketplace/pp/prodview-wyldglsnvhyta (or the `pp?sku=` link in the error), choose **Continue to Subscribe**, and accept the terms. Then run the check again.
- Any other error: stop and report it.

## 3. Deploy

Required parameters:

- `SftpIngressCidr`: Required (only used if Enable SFTP is true): VPC IPv4 CIDR block to restrict access to inbound SFTP connections. Set to '0.0.0.0/0' to allow all access, or set to 'X.X.X.X/32' to restrict to one IP (replace Xs with your IP), or set to another CIDR range. `0.0.0.0/0` allows everyone; narrow it to restrict access.
- `DnsRoute53HostedZoneName`: Required: Route 53 Hosted Zone name in which a DNS record will be created by this template. Must already exist and be the domain part of the Hostname parameter, without trailing dot. E.G. 'internal.mycompany.com'
- `DnsHostname`: Required: The hostname to access the service. E.G. 'app.internal.mycompany.com'. Must be within the Hosted Zone specified.
- `AlbCertificateArn`: Required: Specify the ARN of a ACM Certificate to configure HTTPS.
- `AlbIngressCidr`: Required: VPC IPv4 CIDR block to restrict access to ALB. Set to '0.0.0.0/0' to allow all access, or set to 'X.X.X.X/32' to restrict to one IP (replace Xs with your IP), or set to another CIDR range. `0.0.0.0/0` allows everyone; narrow it to restrict access.

The other 30 parameters have defaults; see the template for optional settings such as instance sizes or an existing VPC.

Set a shell variable for each required parameter (`CERT_ARN`, `DOMAIN` and `SITE_HOSTNAME` come from Preflight):

```bash
SFTP_INGRESS_CIDR="0.0.0.0/0"
DNS_ROUTE53_HOSTED_ZONE_NAME="$DOMAIN"
DNS_HOSTNAME="$SITE_HOSTNAME"
ALB_CERTIFICATE_ARN="$CERT_ARN"
ALB_INGRESS_CIDR="0.0.0.0/0"
```

```bash
aws cloudformation create-stack --stack-name wordpress \
  --template-url https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/93dc9a6f-6b6d-4ab1-a575-67478b7a69a8/template.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameters \
    ParameterKey=SftpIngressCidr,ParameterValue="$SFTP_INGRESS_CIDR" \
    ParameterKey=DnsRoute53HostedZoneName,ParameterValue="$DNS_ROUTE53_HOSTED_ZONE_NAME" \
    ParameterKey=DnsHostname,ParameterValue="$DNS_HOSTNAME" \
    ParameterKey=AlbCertificateArn,ParameterValue="$ALB_CERTIFICATE_ARN" \
    ParameterKey=AlbIngressCidr,ParameterValue="$ALB_INGRESS_CIDR"
```

Terraform alternative:

```hcl
module "wordpress" {
  source = "github.com/ordinaryexperts/terraform-aws-marketplace-oe-patterns-wordpress?ref=3.2.2"

  stack_name = "wordpress"
  sftp_ingress_cidr = "<SftpIngressCidr>"
  dns_route53_hosted_zone_name = "<DnsRoute53HostedZoneName>"
  dns_hostname = "<DnsHostname>"
  alb_certificate_arn = "<AlbCertificateArn>"
  alb_ingress_cidr = "<AlbIngressCidr>"
}
```

## 4. Wait and verify

Creation takes about 15 minutes. The waiter gives up after 60 minutes; if it times out while the stack is still CREATE_IN_PROGRESS, run it again.

```bash
aws cloudformation wait stack-create-complete --stack-name wordpress
aws cloudformation describe-stacks --stack-name wordpress --query 'Stacks[0].Outputs' --output table
```

Stack outputs:

- `VpcIdOutput`: The ID of the VPC.
- `VpcPrivateSubnet1IdOutput`: The ID of the first private VPC subnet.
- `VpcPrivateSubnet2IdOutput`: The ID of the second private VPC subnet.
- `VpcPublicSubnet1IdOutput`: The ID of the first public VPC subnet.
- `VpcPublicSubnet2IdOutput`: The ID of the second public VPC subnet.
- `DnsSiteUrlOutput`: The URL Endpoint
- `SftpEndpoint`: SFTP DNS Endpoint
- `SftpExampleCommand`: Example SFTP connection command. Update to use the correct path to the pem file

Open the URL in `DnsSiteUrlOutput`. The site should respond over HTTPS (`curl -sI "https://$SITE_HOSTNAME/"` returns 200 or a redirect). If creation fails, read the first `CREATE_FAILED` event:

```bash
aws cloudformation describe-stack-events --stack-name wordpress --query "StackEvents[?ResourceStatus=='CREATE_FAILED'] | [-1]"
```

## 5. First login

```text
Click on the DnsSiteUrlOutput link and follow the instructions for installing the WordPress site.
```

Do not retrieve secret values yourself. Open the secret in the AWS Secrets Manager console, or reference it at runtime with a `{{resolve:secretsmanager:...}}` dynamic reference, without printing it.

## 6. Remove

```bash
aws cloudformation delete-stack --stack-name wordpress
aws cloudformation wait stack-delete-complete --stack-name wordpress
```

After deletion, these resources are left behind; delete them yourself when you no longer need them:

- `AsgAppLogGroup` (`AWS::Logs::LogGroup`): kept
- `AsgSystemLogGroup` (`AWS::Logs::LogGroup`): kept
- `DbCluster` (`AWS::RDS::DBCluster`): deleted, but a final snapshot is kept (it costs money until you delete it)
- Secrets Manager secret `wordpress/instance/credentials`: created during deployment by a Lambda function, outside CloudFormation, so deleting the stack does not remove it. Delete it with `aws secretsmanager delete-secret --secret-id wordpress/instance/credentials`
