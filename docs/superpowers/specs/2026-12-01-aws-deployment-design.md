# JobTrackr on AWS: design

Date: 2026-12-01 · Status: approved 2026-12-04

## Intent

Put JobTrackr live on AWS, with the AI follow-up endpoint rewritten as a Python/FastAPI service and every piece of infrastructure defined in Terraform and deployed by GitHub Actions.

**Why:** JobTrackr is a portfolio project for the owner's graduate job search. Target roles (Macquarie Full Stack Developer, NinjaTech AI, Conserve It) ask for Python/FastAPI REST services, AWS, Infrastructure as Code and CI/CD. Today the repo shows none of the first three. Success is a public URL a recruiter can open, plus a repo that honestly supports these CV lines: "FastAPI service on AWS Lambda, infrastructure in Terraform, deployed by GitHub Actions with OIDC."

## Goals

- The React app is served over HTTPS from CloudFront + a private S3 bucket.
- `POST /api/follow-up` runs as Python 3.13 + FastAPI on AWS Lambda, behind API Gateway, on the same CloudFront domain (so the browser still only calls its own origin).
- Behaviour matches today's Node endpoint exactly (fields, limits, status codes, error messages), with its tests ported to pytest.
- All AWS resources are in Terraform: nothing is clicked together in the console except the one-time steps listed under "Owner steps".
- On every push to `main`, GitHub Actions tests everything, then deploys (infra + Lambda code + site) using OIDC: no long-lived AWS keys stored in GitHub.
- Local development still works with `npm run dev` + `npm run dev:api`.

## Non-goals (this project)

- Sign-in, cloud sync, a database: applications stay in the browser's localStorage. (Roadmap step 2, a separate project.)
- A custom domain name: the `*.cloudfront.net` URL is fine for now.
- Multiple environments (staging/prod): one environment.

## Anti-goals (a failure even if it works)

- The Matilda API key appearing in the browser bundle, the Git repo, Terraform state or CI logs.
- A surprise AWS bill: anything that can run up cost must be capped, and the owner is emailed before spend passes US$5/month.
- AWS access keys stored in GitHub secrets.
- The endpoint becoming a free general-purpose chatbot (same guard as today: the server builds the prompt from three validated fields).
- Breaking the existing app: all 79 frontend tests, lint and build must keep passing.

## Constraints

- Region `ap-southeast-2` (Sydney), closest to the owner (Melbourne).
- Stay within AWS free tier in normal use (target: under US$1/month).
- Terraform 1.15 is installed locally. The AWS CLI is not yet installed.
- Matilda has no Python SDK, so the Lambda calls the REST API directly (details below).

## Approaches considered

**Infrastructure as Code tool** (owner's choice):

| | Terraform (chosen) | AWS CDK in Python |
|---|---|---|
| Language | HCL | Python |
| Job market | Most-requested IaC tool, used for AWS and Azure | AWS-only, less common in ads |
| Fit | FastAPI already covers Python; Terraform adds the broadest IaC skill | More Python on GitHub, but a narrower skill |

The owner chose **Terraform**. The README roadmap (which says CDK) will be updated.

**Where the API runs** (builder's call, recorded here): API Gateway HTTP API → Lambda, chosen over a bare Lambda Function URL because API Gateway gives built-in throttling (replacing today's in-process rate limit) and is the standard pattern recruiters recognise. Running a container (ECS/App Runner) was rejected: it costs money 24/7 for an endpoint used a few times a day.

**Lambda packaging** (builder's call): a zip with dependencies, built for `arm64` (cheaper than x86), not a container image. Simpler, and fast cold starts for a small app.

## Design

### Request flow

```
Browser ──▶ CloudFront (HTTPS)
              ├── /*      ──▶ S3 (private; read only via Origin Access Control)
              └── /api/*  ──▶ API Gateway HTTP API (throttled) ──▶ Lambda: FastAPI via Mangum
                                                                    ├── key from SSM Parameter Store (SecureString)
                                                                    └── POST https://matilda.com/api/chat
```

### The Python API (`api/`)

- FastAPI app, wrapped with **Mangum** for Lambda; the same app runs locally under **uvicorn** on `127.0.0.1:8787`, so `vite.config.ts`'s proxy is unchanged.
- **Validation** (Pydantic), identical to the Zod schema: `company` and `title` are trimmed strings, 1 to 120 characters; `dateApplied` is an ISO date (`YYYY-MM-DD`). Extra fields are ignored. Anything else returns **400** `{"error": "Invalid request."}` without calling Matilda.
- **Responses and messages are copied from `server/followUp.ts`:** 200 `{subject, body}`; 503 "AI drafting is not set up on this server." when no key is configured; 502 "Matilda could not draft an email right now. Try again in a moment." on any Matilda failure or an empty reply; 404 for any other path or method; 413 when the body is over 10,000 bytes; 400 "Invalid JSON." for unparseable bodies. Error bodies are `{"error": "..."}`, which the frontend already reads.
- **Prompt and draft parsing** are ported line for line (`buildPrompt`, `parseDraft`, including the fallback subject).
- **"Days ago" uses Melbourne time,** not the Lambda's UTC clock. Otherwise an application sent "today" could read as "1 day ago" early in the morning. The timezone comes from an `APP_TIMEZONE` setting, defaulting to `Australia/Melbourne`.
- **Matilda call** (the same calls the JS SDK v0.4.1 makes): `POST {MATILDA_BASE_URL}/chat` with `Authorization: Bearer <key>`, `X-Matilda-API-Version: 2026-06-23`, and body `{"messages": [{"role": "user", "content": <prompt>}], "responseMode": "instant", "incognito": true}`. The reply is a server-sent event stream. Build the text from `token` events (`data.content`, appended); a `replace` event clears the text, a `safety_replace` event sets it to `data.message`, and an `error` event, or a non-2xx status, counts as failure. Use a 25-second timeout.
- **The Matilda client is injected** as a FastAPI dependency, so tests use a fake and never hit the network.
- **The key** is read once per Lambda cold start from SSM (`/jobtrackr/matilda-api-key`, decrypted) and cached in memory. Locally it comes from `MATILDA_API_KEY` in `.env.local`, as today. No key means 503, as today.

### Frontend changes (small)

- `src/lib/followUpApi.ts`: add a friendly message for **429**: "Too many requests. Wait a minute and try again." (API Gateway's own 429 body isn't in our `{error}` format.) Add a test.
- Nothing else changes. The browser still calls `/api/follow-up` on its own origin.

### Removed

- `server/` (Node dev server and handler), `tsconfig.server.json`, the `@maincode-ai/matilda-client-sdk` and `tsx` dependencies. `npm run dev:api` now starts uvicorn.

### Infrastructure (`infra/`, Terraform)

Two root configurations:

1. **`infra/bootstrap/`** is applied once from the owner's laptop, using local state. It creates the Terraform state S3 bucket (versioned, encrypted, public access blocked), the GitHub OIDC identity provider, and the IAM role GitHub Actions assumes. That role trusts only `repo:saichetankari2001/jobtrackr` on `refs/heads/main`. Its permissions are limited to what the main configuration manages. A small bootstrap state file stays local and is git-ignored; it is easy to recreate.
2. **`infra/`** (main) uses the S3 backend with native lockfile locking (`use_lockfile = true`). It creates:
   - **S3 site bucket:** private, public access blocked, readable only by the CloudFront distribution (OAC).
   - **CloudFront distribution:** default behaviour to S3, with compression and redirect to HTTPS. A small **CloudFront Function** rewrites paths with no file extension (such as `/insights`) to `/index.html`, so React Router deep links work. Distribution-wide custom error pages are deliberately *not* used, because they would turn real API 404s into HTML. The `/api/*` behaviour goes to the API Gateway origin, with caching disabled, all methods allowed, and viewer headers forwarded except Host.
   - **API Gateway HTTP API:** route `POST /api/follow-up` (with `$default` → Lambda, so FastAPI returns the 404s), and stage throttling of rate 1 request/second and burst 5.
   - **Lambda:** Python 3.13, arm64, 256 MB, 30-second timeout. Its IAM role allows only CloudWatch Logs and `ssm:GetParameter` on the one key parameter, plus `kms:Decrypt` if the account needs it for the `aws/ssm` key. Log retention is 14 days.
   - **Cost guard:** an AWS Budgets monthly budget of US$5 with an email alert (the email is a Terraform variable, never committed). Reserved concurrency of 2 on the Lambda, if the account's concurrency quota allows it. New accounts are often capped at 10, which blocks reserving any; in that case, rely on API Gateway throttling and note it in the README.
   - **Outputs:** the site URL and the bucket and distribution IDs that CI needs.
- **The SSM parameter's value is never in Terraform.** The owner creates it once with the AWS CLI. Terraform only references its name/ARN for the IAM policy, so the key is not in state.

### CI/CD (`.github/workflows/ci.yml`)

- **On every push and PR:** the existing frontend job (lint, test, build), plus a new **api** job (Python 3.13: `ruff check`, `pytest`) and an **infra** job (`terraform fmt -check`, `terraform validate`).
- **Pull requests:** `terraform plan` runs, so changes are visible before merging.
- **Push to `main`, after all checks pass,** runs a **deploy** job with `id-token: write` permission that assumes the OIDC role:
  1. build the Lambda zip (dependencies installed for `manylinux2014_aarch64`, binary wheels only)
  2. `terraform apply` (infrastructure + new Lambda code)
  3. `npm run build`, then `aws s3 sync dist/` with long-cache headers for hashed `assets/*` and `no-cache` for `index.html`
  4. invalidate `/index.html` in CloudFront
- Concurrency: one deploy at a time, and deploys are never cancelled mid-run.

### Docs

- README: live URL, an architecture diagram showing the AWS setup, the Tech stack table (Python/FastAPI, Terraform, AWS rows), updated run-locally steps (Python venv), a roadmap tick, and the AWS cost notes.
- `infra/README.md`: one-time owner steps and how to tear everything down (`terraform destroy`).

## Owner steps (only the owner can do these)

1. Install the AWS CLI and sign in to their AWS account with an admin user, for the bootstrap only.
2. Store the Matilda key: `aws ssm put-parameter --name /jobtrackr/matilda-api-key --type SecureString --value ...`
3. Run `terraform apply` in `infra/bootstrap/` once, and copy the printed role ARN into a GitHub Actions variable (not a secret, since an ARN isn't sensitive).
4. Provide the email address for budget alerts, as a GitHub Actions variable.

## Testing

- **pytest:** every case from `server/followUp.test.ts` (prompt content, the "19 days ago" calculation, Subject parsing and fallback, 503/400/200/502, request flags `instant` + `incognito`); the event-stream parser (tokens, replace, safety_replace, error event, non-2xx); HTTP-level tests through FastAPI's TestClient (404, 413, invalid JSON, extra fields ignored); and the Melbourne-timezone date boundary.
- **Frontend:** the 79 existing tests, plus the new 429 message test.
- **After deploying:** open the CloudFront URL, load a deep link (`/insights`), draft a follow-up email, and confirm that a quick burst of requests gets throttled (429).

## Left to the builder

File and module layout inside `api/` and `infra/`, dependency versions, Terraform module split, the exact CloudFront Function code, how the Lambda zip is built (script or Makefile), and wording of the README sections.
