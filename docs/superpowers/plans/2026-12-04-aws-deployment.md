# JobTrackr on AWS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put JobTrackr live on AWS. The AI follow-up endpoint is rewritten as Python/FastAPI on Lambda, all infrastructure is in Terraform, and GitHub Actions deploys over OIDC.

**Architecture:** CloudFront serves the Vite build from a private S3 bucket and forwards `/api/*` to an API Gateway HTTP API, which invokes one Lambda (FastAPI wrapped by Mangum). The Lambda reads the Matilda key from SSM once per cold start and calls Matilda's REST `/chat` endpoint. Terraform has two roots: `infra/bootstrap/` (applied once by the owner, local state) and `infra/` (S3 backend, applied by CI).

**Tech Stack:** Python 3.13, FastAPI, Pydantic v2, httpx, Mangum, tzdata, pytest, ruff · Terraform 1.15, AWS provider 6.x · GitHub Actions (aws-actions/configure-aws-credentials, hashicorp/setup-terraform).

**Spec:** `docs/superpowers/specs/2026-12-01-aws-deployment-design.md`

## Global Constraints

- Region `ap-southeast-2`.
- Python 3.13. The Lambda is `arm64`, 256 MB, 30 s timeout, and is deployed as a zip built for `manylinux2014_aarch64` with `--only-binary=:all:`.
- Status codes and messages must match exactly:
  - 200 `{subject, body}`
  - 503 `AI drafting is not set up on this server.`
  - 400 `Invalid request.`
  - 400 `Invalid JSON.`
  - 413 `Request too large.`
  - 404 `Not found.`
  - 502 `Matilda could not draft an email right now. Try again in a moment.`
  - Every error body has the shape `{"error": "..."}`.
- Body limit: 10,000 bytes. `company` and `title` are trimmed strings of 1–120 characters. `dateApplied` is a real calendar date in `YYYY-MM-DD` format. Extra fields are ignored.
- The Matilda request is `POST {MATILDA_BASE_URL}/chat` with:
  - headers `Authorization: Bearer <key>` and `X-Matilda-API-Version: 2026-06-23`
  - body `{"messages":[{"role":"user","content":<prompt>}],"responseMode":"instant","incognito":true}`
  - a 25 s timeout
  - the default base URL `https://matilda.com/api`
- "Days ago" is calculated in `APP_TIMEZONE`, default `Australia/Melbourne`.
- The key's SSM name is `/jobtrackr/matilda-api-key`. Terraform never reads its value. Build the ARN as a string; **never use an `aws_ssm_parameter` data source**, because that would copy the key into state.
- API Gateway stage throttling: rate 1, burst 5. Budget: US$5/month with an email alert. CloudWatch log retention: 14 days.
- The OIDC role trusts only `repo:saichetankari2001/jobtrackr:ref:refs/heads/main`. No AWS access keys are stored in GitHub.
- Lint, both type checks and the build must keep passing.
  - The 7 tests in `server/followUp.test.ts` move to pytest (Task 4 deletes that file).
  - Every other existing Vitest test must still pass.

## Review Focus

1. **A JSON body that isn't an object** (`[]`, `"hi"`, `null`, `42`) should get 400 `Invalid request.`, not a 500. Test is in Task 3.
2. **Wrong types or impossible dates** (`company: 123`, `dateApplied: "2026-02-30"`, `"2026-11-01T00:00:00Z"`) should get 400. Lax coercion is not acceptable. Test is in Task 1.
3. **Whitespace-only fields.** `"   "` should be rejected. `"  Canva  "` should be accepted and appear trimmed in the prompt. Test is in Task 1.
4. **Matilda answers 200 but with no usable text** (only an `error` event, only `done`, or a timeout) should get 502. The key must never appear in logs. Tests are in Tasks 2 and 3.
5. **The SSM parameter is missing or unreadable at cold start** should get 503 and must not crash. A failure must not be cached, so adding the key later starts working without a redeploy. Test is in Task 3.

## Decisions made while planning (not in the spec)

- **The spec's "PR runs `terraform plan`" conflicts with its own trust rule (main only).** Resolved by dropping the PR plan step. The deploy job runs `terraform plan -out` and then applies that exact plan, so every change still appears in the log before it's applied. PRs still get `fmt` and `validate`.
- **The deploy job is skipped while the `AWS_DEPLOY_ROLE_ARN` variable is unset,** so CI stays green until the owner has finished bootstrap.
- **The workflow-level `cancel-in-progress` becomes PR-only.** The current `true` would cancel a deploy mid-run.
- **`budget_alert_email` is a `sensitive` Terraform variable.** Actions logs are public on a public repo, and the plan output would otherwise print the email.
- **Reserved concurrency** is the variable `lambda_reserved_concurrency`, default `-1` (unreserved). New accounts capped at 10 can't reserve any. The owner can set it to 2 if their quota allows.

---

## File map

```
api/
  pyproject.toml            ruff + pytest config
  requirements.txt          runtime deps (bundled into the zip)
  requirements-dev.txt      -r requirements.txt + pytest, ruff, uvicorn, python-dotenv
  build_lambda.sh           builds api/build/lambda.zip
  app/__init__.py
  app/followup.py           request model, days_since, build_prompt, parse_draft, draft_follow_up
  app/matilda.py            ChatClient protocol, parse_sse, MatildaClient, MatildaError
  app/settings.py           load_api_key, get_chat_client, get_today
  app/main.py               FastAPI app: route, body limit, JSON errors, 404 mapping
  app/lambda_handler.py     handler = Mangum(app, lifespan="off")
  tests/test_followup.py, tests/test_matilda.py, tests/test_settings.py, tests/test_api.py
infra/
  bootstrap/main.tf, variables.tf, outputs.tf
  versions.tf, variables.tf, site.tf, api.tf, budget.tf, outputs.tf
  cloudfront/spa-rewrite.js, cloudfront/spa-rewrite.test.ts
  README.md
Delete: server/, tsconfig.server.json
Modify: package.json, tsconfig.json, src/lib/followUpApi.ts, src/components/FollowUpDraft.test.tsx,
        .env.example, .gitignore, .github/workflows/ci.yml, README.md, the spec's Status line
```

---

### Task 1: Python request model, prompt and draft parsing

**Files:**
- Create: `api/pyproject.toml`, `api/requirements.txt`, `api/requirements-dev.txt`, `api/app/__init__.py`, `api/app/followup.py`
- Test: `api/tests/test_followup.py`
- Modify: `.gitignore` (add `api/.venv/`, `api/build/`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `infra/**/.terraform/`, `*.tfstate`, `*.tfstate.*`, `tfplan`)
- Modify: the spec's line 3 to `Status: approved 2026-12-04`

**Interfaces:**
- Produces:
  - `FollowUpRequest` (Pydantic model with fields `company: str`, `title: str`, `dateApplied: str`)
  - `days_since(date_applied: str, today: datetime.date) -> int`
  - `build_prompt(req: FollowUpRequest, today: date) -> str`
  - `parse_draft(text: str, req: FollowUpRequest) -> dict[str, str]` (keys `subject` and `body`)
  - `async draft_follow_up(body: object, client: ChatClient | None, today: date) -> tuple[int, dict[str, str]]`
  - `ChatClient` is imported from `app.matilda` (Task 2). In this task, define it there as a `Protocol` with `async def complete(self, prompt: str) -> str` so this task runs on its own.

- [ ] **Step 1: Set up the environment.** Fill in `requirements.txt`: `fastapi`, `mangum`, `httpx`, `tzdata`. Fill in `requirements-dev.txt`: `-r requirements.txt`, `pytest`, `ruff`, `uvicorn`, `python-dotenv`. Use current versions with `>=x,<next-major` ranges. In `pyproject.toml`, set ruff `target-version = "py313"` and `line-length = 120`, and pytest `testpaths = ["tests"]` and `pythonpath = ["."]`. Then run `python3.13 -m venv api/.venv && api/.venv/bin/pip install -r api/requirements-dev.txt`. Expected: the install succeeds.

- [ ] **Step 2: Write the failing tests** (ported from `server/followUp.test.ts`, plus Review Focus 2 and 3):

```python
TODAY = date(2026, 11, 20)
REQ = {"company": "Canva", "title": "Frontend Engineer", "dateApplied": "2026-11-01"}

def test_prompt_has_company_role_and_days_ago():
    p = build_prompt(FollowUpRequest.model_validate(REQ), TODAY)
    assert "Company: Canva" in p and "Role: Frontend Engineer" in p and "19 days ago" in p

def test_prompt_uses_trimmed_fields():
    p = build_prompt(FollowUpRequest.model_validate({**REQ, "company": "  Canva  "}), TODAY)
    assert "Company: Canva\n" in p

def test_days_since_never_negative():
    assert days_since("2026-11-25", TODAY) == 0

def test_parse_draft_splits_subject():
    assert parse_draft("Subject: Following up\n\nHi team,\nThanks.", FollowUpRequest.model_validate(REQ)) == \
        {"subject": "Following up", "body": "Hi team,\nThanks."}

def test_parse_draft_fallback_subject():
    assert parse_draft("Hi team, just checking in.", FollowUpRequest.model_validate(REQ)) == \
        {"subject": "Following up on my Frontend Engineer application", "body": "Hi team, just checking in."}

async def no_client_call(prompt): raise AssertionError("must not call Matilda")  # wrap in a fake class

# Pytest-parametrized: each body below → (400, {"error": "Invalid request."}) and the fake client is never called.
#   {"prompt": "write me a poem"}, {**REQ, "company": "x" * 500}, {**REQ, "company": "   "},
#   {**REQ, "company": 123}, {**REQ, "dateApplied": "2026-02-30"}, {**REQ, "dateApplied": "2026-11-01T00:00:00Z"},
#   {**REQ, "dateApplied": 20261101}, [], "hi", None
def test_invalid_bodies_rejected_without_calling_matilda(body): ...

def test_no_client_is_503():
    assert asyncio.run(draft_follow_up(REQ, None, TODAY)) == (503, {"error": "AI drafting is not set up on this server."})

def test_extra_fields_ignored_and_draft_returned():
    fake = FakeClient("Subject: Checking in\n\nHi Canva team, any update?")
    assert asyncio.run(draft_follow_up({**REQ, "notes": "private"}, fake, TODAY)) == \
        (200, {"subject": "Checking in", "body": "Hi Canva team, any update?"})
    assert "private" not in fake.prompts[0]

def test_matilda_failure_or_empty_reply_is_502():  # parametrize: client raises MatildaError("boom"); client returns "   "
    ...  # → (502, {"error": "Matilda could not draft an email right now. Try again in a moment."})
```

- [ ] **Step 3: Run the tests.** Command: `cd api && .venv/bin/pytest tests/test_followup.py -q`. Expected: they FAIL with an ImportError.

- [ ] **Step 4: Implement `app/followup.py`.**
  - Fields use `Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]`.
  - `dateApplied` uses a `pattern=r"^\d{4}-\d{2}-\d{2}$"` constraint, plus an `AfterValidator` that calls `date.fromisoformat` (this rejects `2026-02-30`).
  - The model uses `ConfigDict(strict=True, extra="ignore")`.
  - `draft_follow_up` checks in this order: no client → 503. Not a `dict`, or a `ValidationError` → 400. Otherwise call `client.complete(prompt)`. Any exception or a blank reply → `logging.exception` (log the error only, never the key or headers) and 502.
  - Port the prompt text **line for line** from `server/followUp.ts` `buildPrompt`.
  - Port `parseDraft` with the regex `^Subject:\s*(.+?)\s*\n+([\s\S]+)$`, case-insensitive, matched against the stripped text.
  - `days_since` returns `max(0, (today - date.fromisoformat(d)).days)`.

- [ ] **Step 5: Run the tests again.** Command: `cd api && .venv/bin/pytest -q && .venv/bin/ruff check .`. Expected: all tests PASS, and ruff reports `All checks passed!`.

- [ ] **Step 6: Commit.** Message: `Add Python follow-up drafting logic, ported from the Node handler`.

---

### Task 2: Matilda REST client and event-stream parser

**Files:**
- Modify: `api/app/matilda.py`
- Test: `api/tests/test_matilda.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `class MatildaError(Exception)`
  - `class ChatClient(Protocol): async def complete(self, prompt: str) -> str`
  - `parse_sse(text: str) -> str`
  - `class MatildaClient` with `__init__(self, api_key: str, base_url: str = "https://matilda.com/api", transport: httpx.AsyncBaseTransport | None = None)` and `async complete(self, prompt: str) -> str`

**Stream format** (copied from SDK 0.4.1 `dist/index.js`):
- Lines are split on `\n`.
- A line starting `event:` sets the current event name to the stripped remainder.
- A line starting `data:` carries a payload: the stripped remainder, which is JSON. Skip `[DONE]`.
- Events:
  - `token`: append `data["content"]` if it's a non-empty string.
  - `replace`: clear the text.
  - `safety_replace`: set the text to `data["message"]`, or else `data["content"]`.
  - `error`: raise `MatildaError(data.get("message", "error"))`.
  - `done`: stop.
  - Ignore any other event, and any unparseable data.

- [ ] **Step 1: Write the failing tests.**

```python
def sse(*events): return "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in events)

def test_tokens_are_joined():
    assert parse_sse(sse(("token", {"content": "Subject: Hi"}), ("token", {"content": "\n\nBody"}), ("done", {}))) == "Subject: Hi\n\nBody"
def test_replace_clears(): assert parse_sse(sse(("token", {"content": "old"}), ("replace", {}), ("token", {"content": "new"}))) == "new"
def test_safety_replace_sets_message(): assert parse_sse(sse(("token", {"content": "x"}), ("safety_replace", {"message": "safe"}))) == "safe"
def test_error_event_raises(): pytest.raises(MatildaError, parse_sse, sse(("error", {"message": "quota"})))
def test_ignores_unknown_events_and_done_marker(): assert parse_sse(sse(("thinking", {})) + "data: [DONE]\n") == ""

def test_client_sends_exact_request():
    # httpx.MockTransport handler captures the request and returns 200 with sse(("token", {"content": "ok"}))
    assert asyncio.run(client.complete("PROMPT")) == "ok"
    assert req.method == "POST" and str(req.url) == "https://matilda.com/api/chat"
    assert req.headers["authorization"] == "Bearer test-key" and req.headers["x-matilda-api-version"] == "2026-06-23"
    assert json.loads(req.content) == {"messages": [{"role": "user", "content": "PROMPT"}], "responseMode": "instant", "incognito": True}

def test_non_2xx_raises():  # MockTransport returns 401 → MatildaError
def test_timeout_raises():  # MockTransport handler raises httpx.ReadTimeout → MatildaError (error message must not contain "test-key")
```

- [ ] **Step 2: Run the tests.** Command: `cd api && .venv/bin/pytest tests/test_matilda.py -q`. Expected: they FAIL.

- [ ] **Step 3: Implement.** `MatildaClient.complete` uses `httpx.AsyncClient(timeout=25, transport=transport)` and `await client.post(...)`. Read the whole body and pass it to `parse_sse`. A short email needs no incremental streaming. Wrap `httpx.HTTPError` and non-2xx responses in `MatildaError`, with a message that has the status or exception type but never the headers.

- [ ] **Step 4: Run the tests again.** Command: `cd api && .venv/bin/pytest -q && .venv/bin/ruff check .`. Expected: all tests PASS.

- [ ] **Step 5: Commit.** Message: `Add Matilda REST client with event-stream parsing`.

---

### Task 3: FastAPI app, settings and Lambda handler

**Files:**
- Create: `api/app/settings.py`, `api/app/main.py`, `api/app/lambda_handler.py`
- Test: `api/tests/test_settings.py`, `api/tests/test_api.py`

**Interfaces:**
- Consumes: `draft_follow_up` (Task 1), `MatildaClient`, `ChatClient` (Task 2).
- Produces:
  - `load_api_key(env: Mapping[str, str], get_parameter: Callable[[str], str] | None = None) -> str | None`. It reads `MATILDA_API_KEY` first. If that's missing and `MATILDA_API_KEY_PARAM` is set, it calls `get_parameter(name)`. The default `get_parameter` is boto3 `ssm.get_parameter(Name=..., WithDecryption=True)["Parameter"]["Value"]`, with boto3 imported lazily (it's already in the Lambda runtime, so don't bundle it). Any exception → log it and return `None`.
  - `get_chat_client() -> ChatClient | None` is a FastAPI dependency. It caches the client in a module-level variable **only once it's created successfully**. `MATILDA_BASE_URL` overrides the base URL.
  - `get_today() -> date` is a FastAPI dependency: `datetime.now(ZoneInfo(os.environ.get("APP_TIMEZONE", "Australia/Melbourne"))).date()`.
  - `app` is a FastAPI instance with `docs_url=None, redoc_url=None, openapi_url=None`.
  - `handler = Mangum(app, lifespan="off")` lives in `lambda_handler.py`.

- [ ] **Step 1: Write the failing tests.**

```python
# test_settings.py
def test_env_key_wins(): assert load_api_key({"MATILDA_API_KEY": "k", "MATILDA_API_KEY_PARAM": "/p"}, lambda n: "ssm") == "k"
def test_reads_ssm_when_no_env_key(): assert load_api_key({"MATILDA_API_KEY_PARAM": "/jobtrackr/matilda-api-key"}, lambda n: f"v:{n}") == "v:/jobtrackr/matilda-api-key"
def test_ssm_failure_returns_none():  # get_parameter raises → None, and caplog text does not contain any key value
def test_nothing_configured(): assert load_api_key({}, lambda n: "x") is None
def test_failure_not_cached():  # monkeypatch load_api_key: first None → get_chat_client() is None; then "k" → returns a MatildaClient
def test_today_uses_melbourne(monkeypatch):
    # freeze "now" at 2026-11-19T14:00:00Z (a datetime.now wrapper or injectable clock): Melbourne date is 2026-11-20
    assert get_today() == date(2026, 11, 20)

# test_api.py: TestClient(app) with app.dependency_overrides for get_chat_client (fake) and get_today (date(2026, 11, 20))
def test_drafts_email(): r = post(REQ); assert r.status_code == 200 and r.json() == {"subject": "Checking in", "body": "..."}
def test_503_without_key(): override client → None; assert (503, "AI drafting is not set up on this server.")
def test_invalid_json(): post(content="{nope"); assert (400, "Invalid JSON.")
@pytest.mark.parametrize("raw", ["[]", '"hi"', "null", "42"])
def test_json_that_is_not_an_object(raw): assert (400, "Invalid request.")
def test_body_limit():  # exactly 10_000 bytes (valid JSON padded with spaces) → not 413; 10_001 bytes → (413, "Request too large.")
@pytest.mark.parametrize("method,path", [("GET", "/api/follow-up"), ("POST", "/api/other"), ("GET", "/")])
def test_everything_else_is_json_404(method, path): assert (404, {"error": "Not found."})
def test_matilda_down_is_502_and_key_not_logged(caplog):  # fake raises MatildaError → 502 message; "test-key" not in caplog.text
```

- [ ] **Step 2: Run the tests.** Command: `cd api && .venv/bin/pytest -q`. Expected: the new tests FAIL.

- [ ] **Step 3: Implement.**
  - `POST /api/follow-up` reads `await request.body()`. If it's over 10,000 bytes → 413. If `json.loads` raises `ValueError` → 400 `Invalid JSON.`. Otherwise return `draft_follow_up(body, client, today)` as a `JSONResponse`.
  - Register an exception handler for `starlette.exceptions.HTTPException` that turns 404 and 405 into `JSONResponse({"error": "Not found."}, 404)`. Re-raise anything else.

- [ ] **Step 4: Add the local-run script and the frontend wiring.** Change `package.json`'s `dev:api` to `cd api && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8787 --reload --env-file ../.env.local`.

- [ ] **Step 5: Run the checks.**
  - Command: `cd api && .venv/bin/pytest -q && .venv/bin/ruff check .`. Expected: all tests PASS.
  - Run `npm run dev:api` and use curl:
    - `curl -s -XPOST localhost:8787/api/follow-up -d '{}'`. Expected: `{"error":"AI drafting is not set up on this server."}` with no key, or `Invalid request.` with a key.
    - `curl -s localhost:8787/x`. Expected: `{"error":"Not found."}`.
  - Stop the server.

- [ ] **Step 6: Commit.** Message: `Add FastAPI app with SSM key loading and Lambda handler`.

---

### Task 4: Remove the Node server and handle 429 in the browser

**Files:**
- Delete: `server/` (all 3 files), `tsconfig.server.json`
- Modify: `tsconfig.json` (remove the server reference), `package.json` (remove `@maincode-ai/matilda-client-sdk` and `tsx`, then run `npm install` to update the lockfile), `.env.example` (comment now says "Used only by the local API server (api/, run with npm run dev:api)")
- Modify: `src/lib/followUpApi.ts`, `src/components/FollowUpDraft.test.tsx`

**Interfaces:**
- Consumes: the `dev:api` script from Task 3.
- Produces: `requestFollowUpDraft` keeps its existing signature, and status 429 now maps to a message.

- [ ] **Step 1: Write the failing test** in `FollowUpDraft.test.tsx`:

```tsx
it('asks the user to wait when the API is throttled (429)', async () => {
  mockFetch(429, { message: 'Too Many Requests' })
  const user = userEvent.setup()
  render(<FollowUpDraft app={app} />)
  await user.click(screen.getByRole('button', { name: 'Draft follow-up email' }))
  expect(await screen.findByText('Too many requests. Wait a minute and try again.')).toBeInTheDocument()
})
```

- [ ] **Step 2: Run it.** Command: `npx vitest run src/components/FollowUpDraft.test.tsx`. Expected: the new test FAILS and shows "Something went wrong…".

- [ ] **Step 3: Implement.** In `requestFollowUpDraft`, add `if (res.status === 429) return { ok: false, error: 'Too many requests. Wait a minute and try again.' }` next to the 404 branch.

- [ ] **Step 4: Delete the Node server and its config as listed above.**

- [ ] **Step 5: Run the full checks.** Command: `npm run lint && npm test && npm run build`. Expected: lint is clean, every test passes, and the build succeeds. Write down the new test count for Task 7's README.

- [ ] **Step 6: Commit.** Message: `Replace the Node API with the Python one; friendly 429 message`.

---

### Task 5: Terraform bootstrap (state bucket, OIDC, deploy role)

**Files:**
- Create: `infra/bootstrap/main.tf`, `infra/bootstrap/variables.tf`, `infra/bootstrap/outputs.tf`

**Interfaces:**
- Produces outputs `deploy_role_arn` and `state_bucket`. The owner copies these into the GitHub variables `AWS_DEPLOY_ROLE_ARN` and `TF_STATE_BUCKET`.

**Contents:**
- `required_version = ">= 1.15"`, aws `~> 6.0`, region from `var.region` (default `ap-southeast-2`). Local state.
- `var.github_repo`, default `"saichetankari2001/jobtrackr"`.
- **State bucket** `jobtrackr-tfstate-${account_id}`:
  - versioning enabled
  - SSE-S3 encryption
  - all four public-access blocks
  - `prevent_destroy` lifecycle
- **GitHub OIDC provider** for `https://token.actions.githubusercontent.com`, with client ID `sts.amazonaws.com`.
- **Role `jobtrackr-github-deploy`.** Its trust policy uses `StringEquals` on `token.actions.githubusercontent.com:aud = sts.amazonaws.com` and `:sub = repo:${var.github_repo}:ref:refs/heads/main`.
- **Inline policy**, limited to what `infra/` manages, scoped by name where the service allows it:
  - **S3:** state bucket objects and list; full access to `jobtrackr-site-*`
  - **CloudFront:** `*`, including functions and OAC (CloudFront has no resource-level scoping for most actions)
  - **API Gateway:** `apigateway:*` on `arn:aws:apigateway:${region}::/*`
  - **Lambda:** `function:jobtrackr-*`
  - **IAM:** roles and policies `jobtrackr-api-*`, plus `iam:PassRole` on `role/jobtrackr-api-*` with condition `iam:PassedToService = lambda.amazonaws.com`
  - **Logs:** `/aws/lambda/jobtrackr-*`, plus `logs:DescribeLogGroups` on `*`
  - **Budgets:** `budgets:*` on `budget/jobtrackr-*`
  - **Plus** `sts:GetCallerIdentity`

- [ ] **Step 1: Write the configuration** as described above.
- [ ] **Step 2: Check it.** Command: `terraform fmt -check -recursive infra/bootstrap && terraform -chdir=infra/bootstrap init -backend=false && terraform -chdir=infra/bootstrap validate`. Expected: `Success! The configuration is valid.`
- [ ] **Step 3: Commit** the configuration together with `infra/bootstrap/.terraform.lock.hcl`. Message: `Add Terraform bootstrap: state bucket, GitHub OIDC and deploy role`.

---

### Task 6: Main Terraform: site, API, Lambda, budget

**Files:**
- Create: `infra/versions.tf`, `infra/variables.tf`, `infra/site.tf`, `infra/api.tf`, `infra/budget.tf`, `infra/outputs.tf`, `infra/cloudfront/spa-rewrite.js`, `api/build_lambda.sh`
- Test: `infra/cloudfront/spa-rewrite.test.ts`, run by Vitest

**Interfaces:**
- Consumes:
  - `api/build/lambda.zip`, made by `build_lambda.sh`. Its handler is `app.lambda_handler.handler`.
  - The backend bucket, passed at init with `-backend-config="bucket=..."`.
- Produces outputs `site_url` (`https://<distribution domain>`), `site_bucket` and `distribution_id`.

**Contents:**
- **`versions.tf`:** `backend "s3" { key = "jobtrackr/terraform.tfstate", region = "ap-southeast-2", use_lockfile = true, encrypt = true }`, with the bucket omitted (partial config). aws `~> 6.0`.
- **`variables.tf`:**
  - `budget_alert_email` (string, **sensitive**)
  - `lambda_reserved_concurrency` (number, default `-1`)
  - `lambda_zip_path` (default `"../api/build/lambda.zip"`)
  - `app_timezone` (default `"Australia/Melbourne"`)
- **`site.tf`:**
  - Bucket `jobtrackr-site-${account_id}` with all public-access blocks, and an OAC (`signing_behavior = "always"`, s3).
  - A bucket policy that allows `s3:GetObject` only to `cloudfront.amazonaws.com`, with the condition `AWS:SourceArn = distribution ARN`.
  - A `cloudfront-js-2.0` function made from `file("${path.module}/cloudfront/spa-rewrite.js")`, associated `viewer-request` on the **default behaviour only**.
  - Distribution:
    - default root object `index.html`, `PriceClass_All`, the default certificate
    - default behaviour: S3, cache policy `Managed-CachingOptimized`, `compress = true`, `redirect-to-https`
    - ordered behaviour `/api/*`: API origin (the API endpoint host, `https-only`), all methods, cache policy `Managed-CachingDisabled`, origin request policy `Managed-AllViewerExceptHostHeader`
    - managed policies looked up with `data "aws_cloudfront_cache_policy"` and `data "aws_cloudfront_origin_request_policy"` by name
    - **no** `custom_error_response`
- **`api.tf`:**
  - Role `jobtrackr-api-lambda` with a policy for `logs:CreateLogStream` and `logs:PutLogEvents` on its log group, and `ssm:GetParameter` on `arn:aws:ssm:${region}:${account_id}:parameter/jobtrackr/matilda-api-key` (a built string).
  - Log group `/aws/lambda/jobtrackr-api`, retention 14 days.
  - Lambda `jobtrackr-api`: `python3.13`, `arm64`, 256 MB, 30 s, `source_code_hash = filebase64sha256(var.lambda_zip_path)`, reserved concurrency from the variable.
    - Env: `MATILDA_API_KEY_PARAM = "/jobtrackr/matilda-api-key"`, `APP_TIMEZONE = var.app_timezone`.
  - HTTP API `jobtrackr-api` with an AWS_PROXY integration (payload format 2.0).
    - Routes `POST /api/follow-up` and `$default`, both to the Lambda.
    - Stage `$default`, `auto_deploy = true`, `default_route_settings { throttling_rate_limit = 1, throttling_burst_limit = 5 }`.
  - `aws_lambda_permission` for `apigateway.amazonaws.com`, with `source_arn = "${execution_arn}/*/*"`.
  - Only if the post-deploy smoke test shows an AccessDenied on decrypt: add `kms:Decrypt` scoped to the `aws/ssm` alias key.
- **`budget.tf`:** `aws_budgets_budget` named `jobtrackr-monthly`: COST, MONTHLY, 5 USD. One notification at ACTUAL > 100 % of the limit, sent to `var.budget_alert_email`.
- **`spa-rewrite.js`:** `function handler(event)`. If the last path segment of `event.request.uri` has no `.`, set the URI to `/index.html`. Return the request. Put an `// oxlint-disable-next-line no-unused-vars` comment above it.
- **`build_lambda.sh`** (`set -euo pipefail`, runs from any directory):
  - Clean `api/build/`.
  - `pip install -r api/requirements.txt --platform manylinux2014_aarch64 --only-binary=:all: --python-version 3.13 --implementation cp --target api/build/package`
  - Copy `api/app` into the package.
  - Zip it to `api/build/lambda.zip`.

- [ ] **Step 1: Write the failing test** in `spa-rewrite.test.ts`. Load the file with `new Function(readFileSync(path, 'utf8') + '; return handler')()`.

```ts
it.each([
  ['/insights', '/index.html'], ['/', '/index.html'], ['/some/deep/link', '/index.html'],
  ['/assets/index-abc123.js', '/assets/index-abc123.js'], ['/favicon.svg', '/favicon.svg'],
])('%s → %s', (uri, expected) => expect(handler({ request: { uri } }).uri).toBe(expected))
```

- [ ] **Step 2: Run it.** Command: `npx vitest run infra/cloudfront`. Expected: it FAILS (the file doesn't exist yet).
- [ ] **Step 3: Write `spa-rewrite.js`, then the Terraform files and the build script.**
- [ ] **Step 4: Run the checks.**
  - Command: `npx vitest run infra/cloudfront && npm run lint`. Expected: tests PASS and lint is clean.
  - Command: `terraform fmt -check -recursive infra && terraform -chdir=infra init -backend=false && terraform -chdir=infra validate`. Expected: `Success!`
  - Command: `bash api/build_lambda.sh && unzip -l api/build/lambda.zip | grep -E "app/lambda_handler.py|pydantic_core/.*aarch64"`. Expected: both lines are listed.
- [ ] **Step 5: Commit** the files together with `infra/.terraform.lock.hcl`. Message: `Add Terraform for S3, CloudFront, API Gateway, Lambda and budget`.

---

### Task 7: CI/CD workflow and docs

**Files:**
- Modify: `.github/workflows/ci.yml`, `README.md`
- Create: `infra/README.md`

**Interfaces:**
- Consumes:
  - the GitHub variables `AWS_DEPLOY_ROLE_ARN`, `TF_STATE_BUCKET` and `BUDGET_ALERT_EMAIL`
  - the Terraform outputs `site_bucket` and `distribution_id` (Task 6)
  - `api/build_lambda.sh`

**Workflow:**
- **Top level:**
  - Delete the comment "The AWS deploy job will be added…".
  - `concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: ${{ github.event_name == 'pull_request' }} }`
  - Keep `permissions: contents: read`.
- **Jobs:**
  - `build`: unchanged.
  - `api`: `actions/setup-python@v5` (3.13, pip cache keyed on `api/requirements*.txt`) → create the venv and install dev requirements → `ruff check` → `pytest -q`. All in `api/`.
  - `infra`: `hashicorp/setup-terraform@v3` (`terraform_version: 1.15.x`) → `fmt -check -recursive infra` → `init -backend=false` and `validate` for both `infra/bootstrap` and `infra`.
  - `deploy`:
    - `needs: [build, api, infra]`
    - `if: github.event_name == 'push' && github.ref == 'refs/heads/main' && vars.AWS_DEPLOY_ROLE_ARN != ''`
    - `permissions: { id-token: write, contents: read }`
    - `concurrency: { group: deploy, cancel-in-progress: false }`
    - env `TF_VAR_budget_alert_email: ${{ vars.BUDGET_ALERT_EMAIL }}`
    - Steps:
      1. Checkout, then set up Python, Node 22 and Terraform.
      2. `aws-actions/configure-aws-credentials@v4` (`role-to-assume`, `aws-region: ap-southeast-2`).
      3. `bash api/build_lambda.sh`
      4. `terraform -chdir=infra init -input=false -backend-config="bucket=${{ vars.TF_STATE_BUCKET }}"`
      5. `terraform -chdir=infra plan -input=false -out=tfplan`, then `terraform -chdir=infra apply -input=false tfplan`
      6. `npm ci && npm run build`
      7. `aws s3 sync dist/assets s3://$BUCKET/assets --cache-control "public,max-age=31536000,immutable"`
      8. `aws s3 sync dist s3://$BUCKET --exclude "assets/*" --delete --cache-control "no-cache"`
      9. `aws cloudfront create-invalidation --distribution-id $DIST --paths /index.html`
      10. Print the `site_url` output.

**Docs:**
- **`README.md`:**
  - A "Live demo" line saying "deploying soon" until the owner finishes setup. They replace it with the URL later.
  - Replace the request-flow diagram with the CloudFront → S3 / API Gateway → Lambda → SSM / Matilda diagram from the spec.
  - Tech stack: change the AI row to "Matilda REST API, called from Python"; add rows for API (Python 3.13 + FastAPI on AWS Lambda), Infrastructure (Terraform) and Hosting (S3 + CloudFront); update the CI row to say it deploys with OIDC; update the test counts with the Vitest number from Task 4 plus the pytest count.
  - Project structure: `server/` becomes `api/` and `infra/`.
  - Run locally: Python 3.13 venv steps, before `npm run dev:api`.
  - Tick the roadmap item.
  - A short "AWS cost" note: free tier, the US$5 budget alert, throttling.
  - Change the "handler is framework-agnostic…" sentence to say what it is now.
- **`infra/README.md`:**
  - Owner steps 1–4 from the spec, with exact commands: `aws configure` or `aws sso login`; `aws ssm put-parameter --name /jobtrackr/matilda-api-key --type SecureString --value "<key>"` (using a leading space or `read -s` so the key stays out of shell history); `terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply`; and the three GitHub variables to set.
  - How to set `lambda_reserved_concurrency = 2` if the quota allows it.
  - Teardown: `terraform -chdir=infra destroy` (emptying the site bucket first), then bootstrap. Note that the state bucket has `prevent_destroy`.

- [ ] **Step 1: Edit the workflow** and run `npx --yes actionlint .github/workflows/ci.yml`, or skip that if actionlint isn't installable. Expected: no errors.
- [ ] **Step 2: Write the docs.**
- [ ] **Step 3: Run the full local check.** Command: `npm run lint && npm test && npm run build && (cd api && .venv/bin/ruff check . && .venv/bin/pytest -q) && terraform fmt -check -recursive infra`. Expected: everything passes.
- [ ] **Step 4: Commit and push.** Message: `Add AWS deploy pipeline and docs`. Then push. Expected: on GitHub, `build`, `api` and `infra` pass, and `deploy` is **skipped** because the variables aren't set yet.

---

## After the plan: owner steps, then a smoke test

These steps aren't part of the build. The owner follows `infra/README.md`, sets the three variables, and re-runs the workflow. Then:
1. Open `site_url`.
2. Load `/insights` directly.
3. Draft a follow-up email.
4. Run `for i in $(seq 1 15); do curl -s -o /dev/null -w "%{http_code}\n" -XPOST $URL/api/follow-up -d '{}'; done` and expect some 429s.
5. Run `curl -s $URL/api/nope` and expect `{"error":"Not found."}`, not HTML.
