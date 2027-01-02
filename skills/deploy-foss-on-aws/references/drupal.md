# Deploy Drupal on AWS with FOSSonCloud

Your website. Your AWS account. Nobody else's platform. This guide deploys the FOSSonCloud Drupal stack (pattern 3.4.0, Drupal 11.5.1) from AWS Marketplace into your own AWS account. It is written so that an AI agent can follow it end to end; the only step a human must do is the Marketplace subscription.

Product facts:

- Product code: `prod-72jmxvqxtvs3a`
- Pattern version: `3.4.0`
- Architecture: `x86_64`
- Default instance type: `t3.micro`
- Marketplace listing: https://aws.amazon.com/marketplace/pp/prodview-e3zi4psdfpmog
- Template URL: https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/150f2e07-dc93-4bc9-9c44-c34d2be60c3f/template.yaml
- Deploy page: https://fossoncloud.com/deploy/drupal/

Machine-readable: [catalog.json](https://fossoncloud.com/catalog.json). Agent skill: [https://github.com/ordinaryexperts/fossoncloud-agent-skills](https://github.com/ordinaryexperts/fossoncloud-agent-skills). Source: [https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-drupal](https://github.com/ordinaryexperts/aws-marketplace-oe-patterns-drupal).

## Why this stack

Deploy a production-ready Drupal 11 site on AWS with this CloudFormation template and custom AMI. Provisions VPC, ALB, Auto Scaling Group, Aurora MySQL 8.0, ElastiCache Memcached, EFS, and Route53.

Compared with installing Drupal by hand on one EC2 instance, this stack gives you a managed database with automated backups, a managed cache, HTTPS through a load balancer, an Auto Scaling group that replaces failed instances, shared file storage, and a tested upgrade path for every release.

Estimated AWS infrastructure cost: about $150/month at default sizes (1 t3.micro EC2 instance, 40 GB gp2 root EBS, 1 db.t4g.medium Aurora MySQL instance, 2 cache.t3.micro Memcached nodes, EFS (usage-based, not counted), 1 NAT gateway, 1 ALB, 3 public IPv4 addresses), plus the Marketplace software fee shown on the [listing](https://aws.amazon.com/marketplace/pp/prodview-e3zi4psdfpmog).

## 1. Preflight

Prerequisites:

- A Route 53 public hosted zone for the domain the site will use.
- An ACM certificate in the deployment region covering the site hostname.

```bash
aws sts get-caller-identity                     # credentials work
export AWS_REGION=us-east-1                     # or the region you want
# the domain of your Route 53 public hosted zone
DOMAIN=example.com
# the hostname the site will use, inside that domain
SITE_HOSTNAME=drupal.example.com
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
python3 scripts/check_subscription.py --product-code prod-72jmxvqxtvs3a --version 3.4.0 --instance-type t3.micro --region "$AWS_REGION"
```

Without the skill, run the same check by hand. Use the product's default instance type: Marketplace products only allow the instance types on the listing.

```bash
AMI=$(aws ssm get-parameter --name /aws/service/marketplace/prod-72jmxvqxtvs3a/3.4.0 --query Parameter.Value --output text)
aws ec2 run-instances --dry-run --image-id "$AMI" --instance-type t3.micro --count 1
```

- `DryRunOperation`: subscribed; continue.
- `OptInRequired`: not subscribed. A person must open https://aws.amazon.com/marketplace/pp/prodview-e3zi4psdfpmog (or the `pp?sku=` link in the error), choose **Continue to Subscribe**, and accept the terms. Then run the check again.
- Any other error: stop and report it.

## 3. Deploy

Required parameters:

- `DnsRoute53HostedZoneName`: Required: Route 53 Hosted Zone name in which a DNS record will be created by this template. Must already exist and be the domain part of the Hostname parameter, without trailing dot. E.G. 'internal.mycompany.com'
- `DnsHostname`: Required: The hostname to access the service. E.G. 'app.internal.mycompany.com'. Must be within the Hosted Zone specified.
- `AlbCertificateArn`: Required: Specify the ARN of a ACM Certificate to configure HTTPS.
- `AlbIngressCidr`: Required: VPC IPv4 CIDR block to restrict access to ALB. Set to '0.0.0.0/0' to allow all access, or set to 'X.X.X.X/32' to restrict to one IP (replace Xs with your IP), or set to another CIDR range. `0.0.0.0/0` allows everyone; narrow it to restrict access.

The other 30 parameters have defaults; see the template for optional settings such as instance sizes or an existing VPC.

Set a shell variable for each required parameter (`CERT_ARN`, `DOMAIN` and `SITE_HOSTNAME` come from Preflight):

```bash
DNS_ROUTE53_HOSTED_ZONE_NAME="$DOMAIN"
DNS_HOSTNAME="$SITE_HOSTNAME"
ALB_CERTIFICATE_ARN="$CERT_ARN"
ALB_INGRESS_CIDR="0.0.0.0/0"
```

```bash
aws cloudformation create-stack --stack-name drupal \
  --template-url https://awsmp-cft-965681204057-1750953098383.s3.us-east-1.amazonaws.com/150f2e07-dc93-4bc9-9c44-c34d2be60c3f/template.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameters \
    ParameterKey=DnsRoute53HostedZoneName,ParameterValue="$DNS_ROUTE53_HOSTED_ZONE_NAME" \
    ParameterKey=DnsHostname,ParameterValue="$DNS_HOSTNAME" \
    ParameterKey=AlbCertificateArn,ParameterValue="$ALB_CERTIFICATE_ARN" \
    ParameterKey=AlbIngressCidr,ParameterValue="$ALB_INGRESS_CIDR"
```

Terraform alternative:

```hcl
module "drupal" {
  source = "github.com/ordinaryexperts/terraform-aws-marketplace-oe-patterns-drupal?ref=3.4.0"

  stack_name = "drupal"
  dns_route53_hosted_zone_name = "<DnsRoute53HostedZoneName>"
  dns_hostname = "<DnsHostname>"
  alb_certificate_arn = "<AlbCertificateArn>"
  alb_ingress_cidr = "<AlbIngressCidr>"
}
```

## 4. Wait and verify

Creation takes about 25 minutes. The waiter gives up after 60 minutes; if it times out while the stack is still CREATE_IN_PROGRESS, run it again.

```bash
aws cloudformation wait stack-create-complete --stack-name drupal
aws cloudformation describe-stacks --stack-name drupal --query 'Stacks[0].Outputs' --output table
```

Stack outputs:

- `VpcIdOutput`: The ID of the VPC.
- `VpcPrivateSubnet1IdOutput`: The ID of the first private VPC subnet.
- `VpcPrivateSubnet2IdOutput`: The ID of the second private VPC subnet.
- `VpcPublicSubnet1IdOutput`: The ID of the first public VPC subnet.
- `VpcPublicSubnet2IdOutput`: The ID of the second public VPC subnet.
- `DnsSiteUrlOutput`: The URL Endpoint
- `AlbDnsNameOutput`: The DNS name of the application load balancer.
- `DbClusterEndpointOutput`: The Aurora MySQL writer endpoint. Pre-wired into Drupal's settings.php.
- `ElastiCacheClusterEndpointOutput`: The Memcached cluster configuration endpoint. Pre-wired into Drupal's settings.php under $settings['memcache']['servers'].

Open the URL in `DnsSiteUrlOutput`. The site should respond over HTTPS (`curl -sI "https://$SITE_HOSTNAME/"` returns 200 or a redirect). If creation fails, read the first `CREATE_FAILED` event:

```bash
aws cloudformation describe-stack-events --stack-name drupal --query "StackEvents[?ResourceStatus=='CREATE_FAILED'] | [-1]"
```

## 5. First login

```text
Drupal is installed for you. Log in at the DnsSiteUrlOutput link + /user/login with the username and password in the Drupal admin secret in Secrets Manager (DrupalAdminArn parameter, or <stack name>/drupaladmin/secret), then set your own email address and password under My account > Edit and the site name and email under Configuration > Basic site settings. To enable Memcached as the cache backend after install, SSM-session into the EC2 instance and run: cd /var/www/app/drupal && sudo -u www-data ./vendor/bin/drush en memcache -y, then add $settings['cache']['default'] = 'cache.backend.memcache'; to sites/default/settings.local.php.
```

Do not retrieve secret values yourself. Open the secret in the AWS Secrets Manager console, or reference it at runtime with a `{{resolve:secretsmanager:...}}` dynamic reference, without printing it.

## 6. Remove

```bash
aws cloudformation delete-stack --stack-name drupal
aws cloudformation wait stack-delete-complete --stack-name drupal
```

After deletion, these resources are left behind; delete them yourself when you no longer need them:

- `AsgAppLogGroup` (`AWS::Logs::LogGroup`): kept
- `AsgSystemLogGroup` (`AWS::Logs::LogGroup`): kept
- `DbCluster` (`AWS::RDS::DBCluster`): deleted, but a final snapshot is kept (it costs money until you delete it)
