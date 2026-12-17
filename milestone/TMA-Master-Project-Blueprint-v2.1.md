# MASTER PROJECT BLUEPRINT v2.1: TMA Platform — Multi-Tenant Trekking Management SaaS
### Docker + Git Milestone Workflow (P7–P23)

*Companion to UI/UX Design Plan v2.1, Project Definition Report v2.1, and Technical Design Report v2.1. Supersedes Master Project Blueprint v2 (`TMA-Master-Project-Blueprint-v2.md`). Tracks the delivered P7–P14 + v2.1 baseline and maps the upcoming P15–P23 phases with dependencies, directory targets, and seed-script workflow.*

---

## Source Reconciliation Note

- **Delivered Baseline (P0–P14 + v2.1 Post-P14 Enhancements):** Already built in `mad1` (`tenant_features_service.py`, `theme_loader.py`, Google OAuth & registration OTP, `/trekker/settings`, itinerary layouts/pointers, photo reviews, campaign posters, AWS EC2/Nginx/CI-CD).
- **Upcoming Roadmap (P15–P23):** Confirmed decisions incorporated:
  1. **P20 Departures Split:** Full `Trek` vs. `TrekDeparture` migration (not batch-cloning), re-verifying Postgres `FOR UPDATE` race tests and isolation suite.
  2. **P16 Sender Identities:** Strict send blocking when a tenant has no verified `TenantSenderIdentity` (no shared platform sender fallback).
  3. **Confirmed Assumptions:** AI-scaffolding cleanup + CI grep gate (keeping any graded AI-usage declaration), `Policy`/`PolicyAcceptance` ("PnC"), content-page `AdSlot`s (house promos first, no loading interstitial), per-route telemetry + host-barrier URL-map test, and paid `ItineraryTemplate` marketplace + custom template request workflow.

---

## 1. Unified Directory Structure

Target end-state repository layout covering `[P0-P6]`, `[P7-P14]`, `[v2.1]` (delivered), and `[P15]`–`[P23]` (upcoming):

```
mad1/
├── app/
│   ├── __init__.py                         # create_app(): tenancy, telemetry, theme_loader, CLI commands, scheduler
│   ├── extensions.py                       # db, migrate, login_manager, mail, csrf, scheduler, limiter, HashidConverter
│   │
│   ├── platform/                           # [P8]/[P13]/[v2.1]/[P15-P22] Platform Admin control plane
│   │   ├── __init__.py                     # platform_bp + platform_root_bp
│   │   ├── auth.py
│   │   ├── forms.py
│   │   └── routes.py                       # orgs, subscriptions, sender_identities [P16], templates/policies [P17],
│   │                                       # messages [P18], billing/pricing [P19], itinerary_templates [P20], ads [P22], monitoring/backups
│   │
│   ├── tenancy/                            # [P7]/[v2.1]
│   │   ├── __init__.py
│   │   ├── resolver.py                     # host resolution, platform boundary, OAuth/tunnel redirects
│   │   ├── scoping.py                      # TenantScopedMixin + SQLAlchemy loader criteria
│   │   └── theme_loader.py                 # [v2.1] TenantThemeJinjaLoader + theme-scoped cache
│   │
│   ├── auth/                               # [P0-P6] + [P7]/[P8]/[v2.1]/[P15]
│   │   ├── __init__.py
│   │   ├── decorators.py                   # role_required, requires_capability, protected_capability_required,
│   │   │                                   # trek_content_editor_required, tenant_feature_required, api_key_required [P19]
│   │   ├── forms.py
│   │   └── routes.py                       # register + OTP, Google OAuth, complete-account, forced password reset
│   │
│   ├── main/                               # [P0-P6]
│   ├── admin/                              # Tenant Admin blueprint
│   │   ├── __init__.py
│   │   ├── forms.py
│   │   ├── routes.py                       # dashboard, treks, departures [P20], staff, users, bookings, payments, reports, audit, backups
│   │   ├── roles_routes.py                 # [P8]/[P15] grouped readable roles + plain-English summary
│   │   ├── refund_policy_routes.py         # [P9]/[v2.1]
│   │   ├── manual_booking_routes.py        # [P9]/[v2.1]
│   │   ├── coupons_routes.py               # [P9]/[v2.1]
│   │   ├── campaigns_routes.py             # [P11]/[v2.1]/[P17]/[P18] approved WhatsApp templates, SavedTestRecipient
│   │   ├── call_requests_routes.py         # [P7]
│   │   ├── sender_identity_routes.py       # [P16] request & default-per-category selection
│   │   ├── templates_policies_routes.py    # [P17] sandboxed message templates & versioned policies
│   │   ├── messages_routes.py              # [P18] Messages Sent ledger + single/bulk retry
│   │   ├── billing_api_routes.py           # [P19] usage statements, quotas, tenant API keys
│   │   ├── itinerary_templates_routes.py   # [P20] template picker, Razorpay purchase, custom requests
│   │   ├── branding_routes.py              # [P21] BrandAsset uploads, per-use mapping, PDF watermarks
│   │   └── ads_routes.py                   # [P22] sponsored trek & ad slot controls
│   │
│   ├── staff/                              # [P0-P6] + [P9]/[P10]/[v2.1]/[P15]/[P20]
│   │   ├── __init__.py, forms.py
│   │   └── routes.py                       # manage departures [P20], apply templates [P20], profile w/ My Permissions [P15]
│   │
│   ├── trekker/                            # [P0-P6] + [P9-P11]/[v2.1]/[P17]/[P20]
│   │   ├── __init__.py, forms.py
│   │   └── routes.py                       # browse, departure booking [P20], validate-coupon, policy acceptance [P17], settings/export/delete
│   │
│   ├── public/                             # [P7]/[P10]/[P11]/[v2.1]/[P20]/[P22]
│   │   ├── __init__.py
│   │   └── routes.py                       # landing (photo strip), browse/detail (AdSlots, departures), inline reviews, PDF, legal, unsubscribe
│   │
│   ├── tickets/                            # [P0-P6] + [P12]
│   ├── api/                                # [P0-P6] + [P7]/[P9]/[P11]/[P19]
│   │   ├── ...
│   │   └── messages_api_resource.py        # [P19] POST /api/v1/messages/send (API-key authenticated -> dispatch())
│   │
│   ├── services/
│   │   ├── __init__.py
│   │   ├── audience_service.py, auth_service.py, backup_service.py, booking_service.py
│   │   ├── call_request_service.py, campaign_service.py, coupon_service.py, history_service.py
│   │   ├── id_codec.py, invoice_service.py, itinerary_service.py, media_service.py
│   │   ├── monitoring_service.py           # [P13]/[v2.1]/[P19] per-route latency/error telemetry
│   │   ├── notification_service.py         # [P11]/[P16-P19] strict sender gate, sandboxed render, ledger, metering
│   │   ├── payment_service.py              # [P9]/[P20] departure-scoped FOR UPDATE locking + Route + template purchases
│   │   ├── rbac_service.py                 # [P8]/[P15] readable catalog (label, group, description)
│   │   ├── refund_service.py, review_service.py, tenancy_service.py, tenant_features_service.py
│   │   ├── ticket_service.py, trek_service.py, waitlist_service.py
│   │   ├── sender_identity_service.py      # [P16] Fernet encrypted creds, OTP/SPF/DKIM/WABA checks, strict lookup
│   │   ├── template_service.py             # [P17] SandboxedEnvironment rendering, Meta template sync, starter defaults
│   │   ├── policy_service.py               # [P17] Policy & PolicyAcceptance resolution
│   │   ├── message_log_service.py          # [P18] ledger queries, idempotent backoff retries, dead-letter
│   │   ├── billing_service.py              # [P19] UsageEvent, DailyUsageRollup, BillingAccount, quotas, API keys
│   │   ├── itinerary_template_service.py   # [P20] curated library, deep-copy apply, TemplatePurchase, custom requests
│   │   ├── branding_service.py             # [P21] BrandAsset, SVG sanitization, async WeasyPrint PDF jobs
│   │   └── ad_service.py                   # [P22] AdSlot resolution (house, sponsored, network)
│   │
│   ├── models/                             # SQLAlchemy 2 models
│   │   ├── ... (all v2.1 delivered models)
│   │   ├── tenant_sender_identity.py       # [P16]
│   │   ├── message_template.py             # [P17]
│   │   ├── policy.py, policy_acceptance.py # [P17]
│   │   ├── message_log.py                  # [P18]
│   │   ├── saved_test_recipient.py         # [P18]
│   │   ├── channel_pricing.py, tenant_billing_account.py, usage_event.py, daily_usage_rollup.py, tenant_api_key.py  # [P19]
│   │   ├── trek_departure.py, itinerary_template.py, template_purchase.py, custom_template_request.py  # [P20]
│   │   ├── brand_asset.py, pdf_render_job.py # [P21]
│   │   └── ad_slot.py                      # [P22]
│   │
│   ├── templates/                          # shared/, themes/{glacier_obsidian,modern_alpine}/, auth/, platform/,
│   │                                       # admin/, staff/, trekker/, tickets/, errors/, email/, ads/ [P22]
│   └── static/                             # css/, js/, img/, uploads/{campaigns,profile_pics,treks,brand_assets}
│
├── migrations/versions/                    # Baseline -> v2.1 -> P15..P22 Alembic migrations
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── isolation/                          # Required CI gate (extended in P16, P19, P20, P23)
│   ├── e2e/                                # Playwright (incl. P18 9-step campaign E2E)
│   └── security_swarm/                     # [P23] Adversarial route×role×host & vulnerability swarm
├── nginx/tma_production.conf
├── scripts/
├── .github/workflows/
│   ├── test.yml                            # [P14]/[P15] + AI-scaffolding grep gate
│   ├── deploy.yml                          # AWS EC2 CD
│   └── security-swarm.yml                  # [P23] Nightly staging swarm + Bandit + pip-audit + Schemathesis + ZAP
├── docker-compose.yml / docker-compose.prod.yml / docker-compose.staging.yml [P23]
└── Dockerfile / requirements.txt / .env.example / .env.production.example
```

---

## 2. Git + Docker Workflow

- **Milestone Execution Pipeline (`seed-script-generator` → `code-implementer` → `milestone-tester`):**
  1. For each phase (`P15`–`P23`), author `milestone/P<N>.sh` creating directories and seeding prompt-filled placeholder files (`PROMPT FOR LLM IMPLEMENTATION`, `DEBUGGING`, `OFFLINE DOCKER TEST CASES`), execute it on a phase branch (`phase/P<N>-...`), implement complete production code, **strip all seed prompt scaffolding and debug prints** (enforced by P15's CI grep gate), run tests, and commit cleanly.
- **CI Gates (`.github/workflows/test.yml`):** `compileall`, `ruff`, `flake8`, **P15 AI-scaffolding grep check**, mandatory `tests/isolation/`, `tests/unit/` + `tests/integration/`, **P19 host-barrier route-map check**, and live-seeding verification.
- **Staging Security Swarm (`.github/workflows/security-swarm.yml`, P23):** Nightly against `docker-compose.staging.yml` (two seeded tenants, allowlisted hosts only).

---

## 3. Milestone → Feature → Commit Map (P7–P23)

- **P7–P14 & v2.1 Delivered Baseline:** *Completed in `master`.*

### **P15 — Hygiene, Forced Password Reset & Readable Capabilities**
*Branch: `phase/P15-hygiene-readable-rbac`* | *Depends on: v2.1 Baseline*
- Enforce `must_reset_password=True` on `seed-platform-admin`, `seed-admin`, and `create_organization()` (reusing forced password change flow).
- Strip `PROMPT FOR LLM IMPLEMENTATION` docstrings, `# print(f"[DEBUG]` lines, and `_seed_prompt` fixture keys from source/test/fixture files; add CI grep check in `.github/workflows/test.yml` (keeping any graded AI-usage declaration intact).
- Add `label`, `group`, and `description` columns to `capabilities`; group role-builder checkboxes by area (`Treks`, `Bookings`, `Money`, `Staff`, `Messaging`); add plain-English `"What can this role do?"` summary page and Staff Profile permission summary.

### **P16 — Tenant Sender Identities & Credential Isolation**
*Branch: `phase/P16-sender-identities`* | *Depends on: P15*
- `TenantSenderIdentity` model + Fernet-encrypted per-tenant Meta/Twilio/SMTP credentials.
- Tenant request & category-default UI; Platform Admin verify (OTP, SPF/DKIM, Meta WABA), edit, revoke, reassign + `PlatformAccessLog` auditing.
- Strict enforcement in `dispatch()`: block sending when no verified `TenantSenderIdentity` exists.
- Cross-tenant `TenantSenderIdentity` isolation tests.

### **P17 — Templates, Triggers & Versioned Policies**
*Branch: `phase/P17-templates-policies`* | *Depends on: P16*
- Canonical system event catalog (`otp`, `reset_link`, `booking_confirmed`, `booking_cancelled`, `waitlist_offer`, `invoice_issued`, `refund_processed`, `payment_failed`, `staff_approved`, `ticket_reply`, `departure_reminder`, `review_request`).
- `MessageTemplate` (tenant override → platform default), `SandboxedEnvironment` rendering with whitelisted variable schemas, Meta Cloud API submission/sync, approved-only WhatsApp selector in Campaigns, and starter action-button templates with preview/test-send.
- Versioned `Policy` (`terms`, `privacy`, `refund`, `cancellation`, `safety_waiver`) + `PolicyAcceptance` ledger + template policy footers.

### **P18 — Message Log, Retries, Campaign Verification & Test-Recipient Fix**
*Branch: `phase/P18-message-log-retries`* | *Depends on: P17*
- `MessageLog` ledger + `"Messages Sent"` analytics and category sub-tabs (`All`, `OTP`, `Reset link`, `Invoice`, `Campaign`, `Offers`) for Tenant Admin & Platform Admin.
- Single & bulk UI retries with idempotency keys, exponential backoff, max attempts, `dead_letter` state, consent re-check (preserving critical carve-out), and audit logging.
- Full 9-step mocked campaign E2E test (create → audience → approved template → test-send → launch → per-recipient tracking → delivery receipts → unsubscribe → report).
- Fix test-number prefill bug (`+916394843151` / `current_user.mobile_number` auto-fill in `campaign_detail`) by introducing empty-by-default per-user `SavedTestRecipient`.

### **P19 — Usage Metering, Billing, Messaging API & Route Integrity**
*Branch: `phase/P19-metering-billing-api`* | *Depends on: P18*
- `ChannelPricing`, `TenantBillingAccount` (`plan`/`credits`/`postpaid`, quotas, threshold alerts), `UsageEvent`, and `DailyUsageRollup` (`app`, `campaign`, `api`).
- Billing router in `dispatch()` + Platform Admin monthly usage statements and price table management.
- `TenantApiKey` + `/api/v1/messages/send` calling `dispatch()` with scoped auth and rate limits.
- Per-route latency/error telemetry in `/platform/monitoring` + automated full-URL-map host-barrier test in `tests/isolation/`.

### **P20 — Repeatable Departures & Itinerary Template Library**
*Branch: `phase/P20-departures-templates`* | *Depends on: v2.1 Baseline (migrate early)*
- Split `Trek` (plan, itinerary, media, reviews) from `TrekDeparture` (dates, slots, price override, status); migrate `Booking`, `WaitlistEntry`, and `confirm_payment()` to `departure_id` with `SELECT ... FOR UPDATE` on `trek_departures`; re-run race and isolation suites.
- Curated `ItineraryTemplate` library with deep-copy apply; `TemplatePurchase` via Razorpay + `itinerary.use_templates` capability; `CustomTemplateRequest` brief/quote/pay/deliver flow.

### **P21 — Tenant Branding Assets, Watermarks & PDF Polish**
*Branch: `phase/P21-branding-pdf-polish`* | *Depends on: P20*
- `BrandAsset` model (`primary_logo`, `monochrome_logo`, `favicon`, `watermark`, `email_header`, `pdf_header`) with SVG script sanitization and EXIF stripping; per-use branding form.
- WeasyPrint PDF watermarks (opacity, `centered`/`tiled`/`corner`, toggle) on itineraries (and optionally invoices), cover page, branded header/footer with page numbers, and `PdfRenderJob` background execution for 1 GB EC2 safety.

### **P22 — Front Page Moving Photo Strip & Ad Slots**
*Branch: `phase/P22-frontpage-ads`* | *Depends on: P21*
- Accessible `TrekMedia` moving strip (hover zoom/caption, pause button, `prefers-reduced-motion`, lazy loading, `srcset`, reserved height for zero CLS).
- `AdSlot` system (`header`, `sidebar`, `in_feed`, `footer`) supporting house promos, sponsored treks, and ad network tags exclusively on browse/trek-detail pages, gated by consent and `ads` feature flag.

### **P23 — Security Swarm & Nightly CI Gate**
*Branch: `phase/P23-security-swarm`* | *Depends on: P15–P22*
- Two-tenant staging compose stack (`docker-compose.staging.yml`) + allowlisted target guard.
- Adversarial `tests/security_swarm/` covering route×role×host matrix, ID guessing, webhook tampering, cookies/rate limits, SSTI, SVG XSS, open redirects, sender spoofing, and API key scope abuse.
- Nightly CI workflow (`.github/workflows/security-swarm.yml`) running Pytest swarm, Schemathesis, OWASP ZAP baseline, Bandit, and `pip-audit`; every finding becomes a permanent `tests/isolation/` regression test.

---

### Phase Summary Table (P15–P23)

| Phase | Focus | Depends On | Primary Risk if Rushed |
|---|---|---|---|
| P15 | Hygiene, Forced Reset, Readable RBAC | v2.1 Baseline | CI grep breaking legitimate strings or missing forced reset on seeds |
| P16 | Tenant Sender Identities | P15 | Cross-tenant credential/sender leak or unblocked fallback send |
| P17 | Templates, Triggers & Policies | P16 | SSTI in user-authored templates or unapproved WhatsApp template send |
| P18 | Message Log, Retries & Campaign E2E | P17 | Duplicate sends without idempotency or retries bypassing consent |
| P19 | Metering, Billing, API & Route Integrity | P18 | Unmetered API sends or newly added routes bypassing host barrier |
| P20 | Departures & Itinerary Templates | v2.1 Baseline | Regressing `FOR UPDATE` race safety during `TrekDeparture` migration |
| P21 | Branding, Watermarks & PDF Polish | P20 | SVG XSS or synchronous WeasyPrint OOM on 1 GB EC2 |
| P22 | Front Page Photo Strip & Ad Slots | P21 | Layout shift (CLS), missing reduced-motion, or AdSense policy violation |
| P23 | Security Swarm & Nightly CI Gate | P15–P22 | Misconfigured swarm hitting non-staging hosts or noisy false positives |
