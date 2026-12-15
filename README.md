# FOSSonCloud agent skills

An agent skill that deploys FOSSonCloud open-source applications (Mastodon, PeerTube, Pixelfed, Bluesky PDS, Jitsi, Zulip, Discourse, Drupal, WordPress and Consul Democracy) into your own AWS account. Each product is a production-ready CloudFormation stack from AWS Marketplace. The agent does the work; the only human step is subscribing to the product in AWS Marketplace.

## Install in Claude Code

```
/plugin marketplace add ordinaryexperts/fossoncloud-agent-skills
/plugin install fossoncloud@fossoncloud
```

## Use in other agents

Point the agent at `skills/deploy-foss-on-aws/SKILL.md`. It needs the AWS CLI v2, Python 3 and AWS credentials.

## Example prompt

> Install Mastodon on AWS at social.example.com

## Generated files

`skills/deploy-foss-on-aws/references/` is generated from `ordinaryexperts/patterns-dashboard`. Don't edit it by hand; change the catalog there and regenerate.

## Tests

```
python3 -m pytest tests -q
```

## License

MIT
