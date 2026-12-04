# JobTrackr infrastructure

All AWS resources are defined here in Terraform. There are two configurations:

| Folder | What it creates | Who applies it |
|---|---|---|
| `bootstrap/` | The Terraform state bucket, GitHub's OIDC identity provider, and the role GitHub Actions deploys with | You, once, from your laptop (local state) |
| `infra/` (this folder) | S3 site bucket, CloudFront (with the SPA rewrite function), API Gateway, the Lambda and its role, log group, and the US$5 budget alert | GitHub Actions, on every push to `main` |

Region: `ap-southeast-2` (Sydney).

## One-time setup

1. **Install the AWS CLI and sign in** with an admin user (only needed for this setup):
   ```bash
   brew install awscli
   aws configure          # or: aws configure sso && aws sso login
   aws sts get-caller-identity
   ```

2. **Store the Matilda API key in SSM Parameter Store.** `read -s` keeps the key out of your shell history and off the screen:
   ```bash
   read -s MATILDA_KEY && aws ssm put-parameter --region ap-southeast-2 \
     --name /jobtrackr/matilda-api-key --type SecureString --value "$MATILDA_KEY" && unset MATILDA_KEY
   ```
   Terraform never reads this value, so the key is not in Terraform state, the repo or CI logs.

3. **Create the state bucket and deploy role:**
   ```bash
   terraform -chdir=infra/bootstrap init
   terraform -chdir=infra/bootstrap apply
   ```
   Keep the generated `infra/bootstrap/terraform.tfstate` safe (it is git-ignored). If it's lost, the resources can be imported again.

4. **Add two GitHub Actions variables and one secret.** Go to Settings → Secrets and variables → Actions.

   | Name | Where | Value |
   |---|---|---|
   | `AWS_DEPLOY_ROLE_ARN` | **Variables** tab | the `deploy_role_arn` output from step 3 |
   | `TF_STATE_BUCKET` | **Variables** tab | the `state_bucket` output from step 3 |
   | `BUDGET_ALERT_EMAIL` | **Secrets** tab | the email address for cost alerts. It's a secret so GitHub hides it in the public Actions logs |

   If your account already has a GitHub OIDC provider, step 3 fails with `EntityAlreadyExists`. Import it first: `terraform -chdir=infra/bootstrap import aws_iam_openid_connect_provider.github arn:aws:iam::<account id>:oidc-provider/token.actions.githubusercontent.com`

5. **Deploy.** Re-run the latest CI workflow on `main` (Actions → CI → Re-run all jobs), or push a commit. The `deploy` job prints the live URL at the end.

## Checking it works

```bash
URL=https://<your distribution>.cloudfront.net
curl -s $URL/insights | head -c 100          # HTML: deep links work
curl -s $URL/api/nope                         # {"error":"Not found."}, not HTML
for i in $(seq 1 15); do curl -s -o /dev/null -w "%{http_code} " -XPOST $URL/api/follow-up -d '{}'; done   # some 429s
```
Then open the site and draft a follow-up email. If drafting returns "not set up", check the Lambda's logs in CloudWatch (`/aws/lambda/jobtrackr-api`). If they show an AccessDenied on `kms:Decrypt`, add that permission to the Lambda role in `api.tf`.

## Optional: cap Lambda concurrency

New AWS accounts often have a concurrency quota of 10, which leaves nothing to reserve. Check yours:
```bash
aws lambda get-account-settings --query 'AccountLimit.ConcurrentExecutions'
```
If it's 1000, set `lambda_reserved_concurrency` to `2` (in `variables.tf`, or as `TF_VAR_lambda_reserved_concurrency` in the deploy job) for a hard cap on top of API Gateway throttling.

## Tearing it all down

```bash
BUCKET=$(terraform -chdir=infra output -raw site_bucket)
aws s3 rm "s3://$BUCKET" --recursive
terraform -chdir=infra destroy
```
Then the bootstrap. The state bucket has `prevent_destroy`, so remove that lifecycle block first, empty the bucket (including old versions), and run `terraform -chdir=infra/bootstrap destroy`. Finally, delete the SSM parameter.
