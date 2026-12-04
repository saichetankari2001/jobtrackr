# JobTrackr

[![CI](https://github.com/saichetankari2001/jobtrackr/actions/workflows/ci.yml/badge.svg)](https://github.com/saichetankari2001/jobtrackr/actions/workflows/ci.yml)

A job application tracker that helps you learn from your job search, not just record it. Move applications across a Kanban board, get flagged when one needs a follow-up, and see which resume version and which kinds of roles actually lead to interviews.

I built it for my own graduate job search: my inbox told me *what* happened to each application, but never *why*.

**Live demo:** deploying to AWS soon (S3 + CloudFront, with a Python API on Lambda).

![JobTrackr board with applications in Saved, Applied, Interview, Offer and Rejected columns](docs/screenshots/board.png)

## Features

- **Kanban board.** Drag applications between Saved, Applied, Interview, Offer and Rejected, with a mouse, by touch, or with the keyboard.
- **Search.** Filter the board by company or role as you type. Press `/` to jump to search, `Esc` to clear it, and `N` on any page to add an application. Press `?` (or the ? button) to see every shortcut.
- **Follow-up flags.** Anything still in Applied after 14 days is highlighted, so no application goes quiet unnoticed. One click on the follow-up count shows only those cards.
- **Resume version tracking.** Record which tailored resume you sent to each company.
- **Insights.** Applications sent this week (compared with last week), median reply time, response rate, interview rate, and interview rate by resume version and role type. Small samples are marked so one lucky application doesn't read as "100% success".
- **AI follow-up emails, powered by [Matilda](https://maincode.com/matilda/api).** For an application with no reply, Matilda drafts a short follow-up email you can review and copy. Only the company, role and date are sent; your notes never leave the browser.
- **Backup.** Export and import your data as JSON. Imports are validated and merged, never overwritten blindly.
- **Duplicate warning.** Adding a job you already track (same company and role, or same job link) shows a warning, so you don't apply twice by accident.
- **Undo delete.** Deleting is instant, with an Undo button for 8 seconds instead of an "Are you sure?" popup.
- **Spreadsheet export.** Download every application as a CSV that opens cleanly in Excel or Google Sheets.
- **Sample data.** One click loads a realistic board, so you can try it without typing anything.

| Insights | Add / edit | Mobile |
|---|---|---|
| ![Insights page with interview rate charts](docs/screenshots/insights.png) | ![Edit application dialog](docs/screenshots/edit-form.png) | ![Board on a phone](docs/screenshots/mobile-board.png) |

## Tech stack

| Area | Choice | Why |
|---|---|---|
| Framework | React 19 + TypeScript, built with Vite | Type safety and fast builds. Vite outputs static files, ideal for S3 + CloudFront hosting |
| Styling | Tailwind CSS v4 with design tokens | Colours and fonts defined once in `index.css` and used everywhere |
| State | Zustand with `persist` | Small and simple. All data access goes through one store, so swapping localStorage for an API later touches one file |
| Forms | React Hook Form + Zod | One Zod schema is both the TypeScript type and the validation rules |
| Drag and drop | dnd-kit | Maintained, and supports keyboard and screen readers |
| Charts | Recharts, lazy-loaded | Only downloaded when Insights is opened |
| Testing | Vitest + Testing Library, pytest | 78 frontend tests (including full user flows and keyboard drag and drop) and 51 API tests |
| API | Python 3.13 + FastAPI on AWS Lambda (via Mangum), behind API Gateway | A small, typed endpoint that costs nothing when idle. Pydantic validates every request |
| AI | Matilda REST API, called from Python | Australian-made model. The API key lives in AWS SSM Parameter Store, never in the browser or the repo |
| Hosting | S3 + CloudFront | The site and the API share one HTTPS domain, so the browser only talks to its own origin |
| Infrastructure | Terraform | Every AWS resource is in code: buckets, CDN, API, Lambda, IAM roles and a cost alert |
| CI/CD | GitHub Actions | Every push is linted, tested and built. Pushes to main deploy to AWS, signing in with OIDC: no AWS keys stored in GitHub |

## Engineering decisions worth calling out

- **Accessibility first.** Keyboard drag and drop with screen-reader announcements, a native `<dialog>` for focus trapping, form errors linked to their inputs, and a table view behind every chart. A component test caught a header button that screen readers would have read as "Addapplication".
- **Colour-blind-safe status palette.** A palette validator showed the original Offer (green) and Rejected (red) colours were indistinguishable with red-green colour blindness (ΔE 1.2). The colours were re-picked to ΔE 7.9, and every status is also labelled in text.
- **Code splitting.** Lazy-loading the Insights page cut the initial JavaScript bundle from 804 KB to 436 KB.
- **Honest reply-time stats.** The app records when an application *first* got a reply (kept from Interview to Offer, cleared if a card is moved back by mistake) and reports the median, so one slow company can't skew it. The new field is optional, so older saved data and backups still load. Tested in Melbourne, UTC and Los Angeles timezones.
- **Timezone-safe dates.** `new Date('2026-11-06')` is parsed as UTC, which in Melbourne (UTC+11) can land on the wrong day. Dates are parsed as local calendar dates, with tests.
- **Untrusted input is validated.** Backup files are checked record by record with Zod before anything reaches the store.
- **CSV injection protection.** Exported cells that start with `=`, `+`, `-` or `@` are prefixed so Excel shows them as text instead of running them as formulas. A note like `=HYPERLINK(...)` can't turn into a live link.
- **Safe links.** The "Open job posting" link only appears for `http`/`https` URLs, so a pasted `javascript:` link can never run, and it opens with `rel="noopener noreferrer"`.
- **Self-hosted fonts.** No runtime requests to third-party font servers.
- **AI keys stay server-side.** The browser calls its own `/api/follow-up` endpoint; only the server holds the Matilda key. The server builds the prompt from three validated fields (company, role, date), so the endpoint can't be used as a free general-purpose chatbot. Requests are incognito, size-capped and throttled by API Gateway (1 request a second, bursts of 5).
- **No surprise AWS bill.** The API costs nothing when idle, throttling caps how fast it can be called, and an AWS Budgets alert emails me when spend is forecast to pass US$5 a month.
- **Least-privilege deploys.** GitHub Actions assumes an AWS role that only trusts this repository's main branch and is scoped to JobTrackr's resources wherever AWS allows it (CloudFront and API Gateway permissions are account-wide). The Lambda itself can only write its logs and read one SSM parameter.

```
Browser ──▶ CloudFront (HTTPS)
              ├── /*      ──▶ S3 (private; read only via Origin Access Control)
              └── /api/*  ──▶ API Gateway HTTP API (throttled) ──▶ Lambda: FastAPI via Mangum
                                                                    ├── key from SSM Parameter Store (SecureString)
                                                                    └── POST https://matilda.com/api/chat
```

## Project structure

```
src/
  types/        Data model (Zod schema = types + validation)
  store/        Zustand store, the only place data is read or written
  lib/          Pure logic: dates, insights, backup, sample data (unit tested)
  components/   Board, cards, form, modal, charts
  pages/        Board, Insights and Not found screens
api/            Python FastAPI service: Matilda follow-up drafting (runs on AWS Lambda)
infra/          Terraform: S3, CloudFront, API Gateway, Lambda, IAM, budget (see infra/README.md)
```

## Run it locally

Requires Node.js 20.19 or later.

```bash
git clone https://github.com/saichetankari2001/jobtrackr.git
cd jobtrackr
npm install
npm run dev        # http://localhost:5173
```

### Optional: AI follow-up emails

Requires Python 3.13.

1. Create a Matilda API key at [matilda.com/settings/api-keys](https://matilda.com/settings/api-keys).
2. `cp .env.example .env.local` and paste the key into `.env.local` (git-ignored).
3. Set up the API once: `python3.13 -m venv api/.venv && api/.venv/bin/pip install -r api/requirements-dev.txt`
4. In a second terminal, run `npm run dev:api`. Vite forwards `/api` requests to it.

Without a key the app works normally; the draft button just explains that AI drafting isn't set up.

| Command | What it does |
|---|---|
| `npm run dev:api` | Start the local Python API server for AI drafting |
| `cd api && .venv/bin/pytest` | Run the API tests |
| `npm test` | Run the test suite once |
| `npm run test:watch` | Re-run tests on every change |
| `npm run build` | Type-check and build for production into `dist/` |
| `npm run lint` | Lint with oxlint |

## Roadmap

- [ ] Deploy to AWS: S3 + CloudFront for the site, the AI endpoint rewritten in Python/FastAPI on Lambda, all defined in Terraform and deployed by GitHub Actions ([design](docs/superpowers/specs/2026-12-01-aws-deployment-design.md)). Code and infrastructure are done; going live once the one-time AWS setup in [infra/README.md](infra/README.md) is run
- [ ] Sign-in and cloud sync: Cognito, API Gateway, Lambda and DynamoDB
- [ ] Dark mode

## AWS cost

Normal use fits in the AWS free tier: S3 and CloudFront serve a few hundred KB of static files, and the Lambda only runs when someone drafts an email. API Gateway throttling (1 request a second, bursts of 5) limits how fast the API can be called, and an AWS Budgets alert emails me if spend is forecast to pass US$5 in a month.

## Data and privacy

All data is stored in your browser's localStorage and never sent anywhere. Use **Export backup** to keep a copy or move it to another browser.
