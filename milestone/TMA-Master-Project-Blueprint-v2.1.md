# MASTER PROJECT BLUEPRINT v2.1: TMA Platform — Multi-Tenant Trekking Management SaaS
### Docker + Git Milestone Workflow (P7–P27)

*Companion to UI/UX Design Plan v2.1, Project Definition Report v2.1, and Technical Design Report v2.1. Supersedes Master Project Blueprint v2 (`TMA-Master-Project-Blueprint-v2.md`). Tracks the delivered P7–P27 architecture, repository layout, CI/DevTools workflow, and seed-script deliverables.*

---

## Source Reconciliation Note

- **Delivered Baseline (P0–P14 + v2.1 Post-P14 Enhancements):** Already built in `mad1` (`tenant_features_service.py`, `theme_loader.py`, Google OAuth & registration OTP, `/trekker/settings`, itinerary layouts/pointers, photo reviews, campaign posters, AWS EC2/Nginx/CI-CD).
- **Upcoming Roadmap (P15–P23):** Confirmed decisions incorporated:
  1. **P20 Departures Split:** Full `Trek` vs. `TrekDeparture` migration (not batch-cloning), re-verifying Postgres `FOR UPDATE` race tests and isolation suite.
  2. **P16 Sender Identities:** Strict send blocking when a tenant has no verified `TenantSenderIdentity` (no shared platform sender fallback).
  3. **Confirmed Assumptions:** AI-scaffolding cleanup + CI grep gate (keeping any graded AI-usage declaration), `Policy`/`PolicyAcceptance` ("PnC"), content-page `AdSlot`s (house promos first, no loading interstitial), per-route telemetry + host-barrier URL-map test, and paid `ItineraryTemplate` marketplace + custom template request workflow.

---

## 1. Unified Directory Structure

Target repository layout covering `[P0-P6]`, `[P7-P14]`, `[v2.1]`, `[P15]`–`[P23]`, and `[P24]`–`[P27]`:

```
mad1/
├── app/
│   ├── __init__.py                         # create_app(): tenancy, telemetry, theme_loader, CLI commands, scheduler
│   ├── extensions.py                       # db, migrate, login_manager, mail, csrf, scheduler, limiter, HashidConverter
│   │
│   ├── platform/                           # [P8]/[P13]/[v2.1]/[P15-P27] Platform Admin control plane
│   │   ├── __init__.py                     # platform_bp + platform_root_bp
│   │   ├── auth.py
│   │   ├── forms.py
│   │   └── routes.py                       # orgs, subscriptions, sender_identities [P16 + direct create],
│   │                                       # templates/requests [P17/P25], policies [P17], messages [P18 + filter],
│   │                                       # billing/invoices/plans/settings [P19/P23+/P26],
│   │                                       # itinerary_templates gallery/custom PDF [P20/P24],
│   │                                       # agency contracts & connect discussions [P27], monitoring/backups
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
│   │   ├── routes.py                       # dashboard, treks, staff, users, bookings, payments, reports, audit, backups
│   │   ├── roles_routes.py                 # [P8]/[P15] grouped readable roles + plain-English summary
│   │   ├── refund_policy_routes.py         # [P9]/[v2.1]
│   │   ├── manual_booking_routes.py        # [P9]/[v2.1]
│   │   ├── coupons_routes.py               # [P9]/[v2.1]
│   │   ├── campaigns_routes.py             # [P11]/[v2.1]/[P17]/[P18] approved WhatsApp templates, SavedTestRecipient
│   │   ├── call_requests_routes.py         # [P7]
│   │   ├── sender_identity_routes.py       # [P16] request & default-per-category selection
│   │   ├── template_policy_routes.py       # [P17]/[P25] template change requests + versioned policies
│   │   ├── messages_routes.py              # [P18] Messages Sent ledger + single/bulk retry
│   │   ├── billing_routes.py               # [P19]/[P23+] usage statements, platform invoice PDFs, tenant API keys
│   │   ├── platform_connect_routes.py      # [P27] Agency <-> Platform Contract acceptance, PDF & issue connect hub
│   │   ├── departures_templates_routes.py  # [P20]/[P24] departures, view gallery previews, purchase, custom PDF briefs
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
│   │   ├── sender_identity_service.py      # [P16] Fernet encrypted creds, platform direct create, strict lookup
│   │   ├── template_service.py             # [P17]/[P25] SandboxedEnvironment, Meta template sync, template requests
│   │   ├── policy_service.py               # [P17] Policy & PolicyAcceptance resolution
│   │   ├── message_log_service.py          # [P18] ledger queries, idempotent backoff retries, dead-letter
│   │   ├── billing_service.py              # [P19]/[P23+] UsageEvent, rollups, quotas, invoices, autopay, API keys
│   │   ├── platform_config_service.py      # [P26] DB-driven PlatformSetting & SubscriptionPlanConfig resolver
│   │   ├── contract_connect_service.py     # [P27] AgencyContract lifecycle, billing sync, PDF, & discussion threads
│   │   ├── itinerary_template_service.py   # [P20]/[P24] curated library, view previews, archive, sample PDF briefs
│   │   ├── branding_service.py             # [P21] BrandAsset, SVG sanitization, async WeasyPrint PDF jobs
│   │   └── ad_service.py                   # [P22] AdSlot resolution (house, sponsored, network)
│   │
│   ├── models/                             # SQLAlchemy 2 models
│   │   ├── ... (all v2.1 delivered models)
│   │   ├── tenant_sender_identity.py       # [P16]
│   │   ├── message_template.py             # [P17] MessageTemplate + [P25] MessageTemplateRequest
│   │   ├── policy.py                       # [P17] Policy & PolicyAcceptance
│   │   ├── message_log.py                  # [P18] MessageLog + SavedTestRecipient
│   │   ├── billing.py                      # [P19]/[P23+]/[P26] ChannelPricing, TenantBillingAccount, UsageEvent,
│   │   │                                   # DailyUsageRollup, TenantApiKey, PlatformTenantInvoice,
│   │   │                                   # PlatformBillingTransaction, PlatformSetting, SubscriptionPlanConfig
│   │   ├── trek_departure.py               # [P20]
│   │   ├── itinerary_template.py           # [P20]/[P24] ItineraryTemplate, TemplatePurchase, CustomTemplateRequest
│   │   ├── brand_asset.py                  # [P21] BrandAsset, TenantBrandConfig, PdfRenderJob
│   │   ├── ad_slot.py                      # [P22]
│   │   └── agency_platform.py              # [P27] AgencyContract, AgencyDiscussionThread, AgencyDiscussionMessage
│   │
│   ├── templates/                          # shared/, themes/{glacier_obsidian,modern_alpine}/, auth/, platform/,
│   │                                       # admin/ (incl. platform_connect.html [P27]), staff/, trekker/, tickets/,
│   │                                       # errors/, email/ (incl. agency_contract_pdf.html [P27])
│   └── static/                             # css/, js/, img/, uploads/{campaigns,profile_pics,treks,brand_assets}
│
├── migrations/versions/                    # Baseline -> v2.1 -> P15..P27 (`t3u4v5w6x7y8`) Alembic migrations
├── docs/DEV_TOOLS_GUIDE.md                 # [P26] Make & PowerShell developer tooling guide
├── scripts/
│   ├── generate_commit_msg.py              # [P26] Conventional commit draft helper
│   └── merge_prod_env.py                   # [P26] Deploy workflow env merger
├── Makefile / dev.ps1 / pyproject.toml / .pre-commit-config.yaml / .sqlfluff  # [P26] Offline lint/test/hooks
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

## 3. Milestone → Feature → Commit Map (P7–P27)

- **P7–P23 Roadmap Baseline:** *Completed and merged into `master` (`a87207e` + migration `16d5fa9`).*

### **P23+ & Direct Sender Creation — Platform Billing Invoices, Autopay & Sender Provisioning**
*Commits: `cab9512`, `3c2db2f` | Migration: `p9q0r1s2t3u4`*
- Direct Platform Admin creation of `TenantSenderIdentity` records with encrypted provider tokens and immediate verification on `/platform/sender-identities`.
- `PlatformTenantInvoice`, `PlatformBillingTransaction`, monthly rent / feature add-ons / Autopay mandate / due-day controls across `/platform/billing` and `/platform/organizations/<id>#tenant-billing`, plus owner email PDF delivery and Tenant Admin read-only invoice PDF downloads (`/admin/billing`).

### **P24 — Itinerary View Gallery, Marketplace Pricing & Custom Agency Sample PDF Upload**
*Commit: `03b1996` | Migration: `q0r1s2t3u4v5`*
- Live UI & PDF view gallery (`/platform|admin/itinerary-templates/views/<style>/preview` across `accordion`, `timeline`, `magazine`, `pdf_brochure`).
- Platform marketplace create/update/price/archive/remove (`layout_style`, `style_notes`, `is_archived`), plus agency sample reference PDF upload (`reference_pdf_path`) on `CustomTemplateRequest`.

### **P25 — Platform-Governed Message Template Requests & Cross-Tenant Ledger Filters**
*Commits: `ae08a44`, `824d726`, `f4f9500` | Migration: `r1s2t3u4v5w6`*
- Added `MessageTemplateRequest` workflow: tenants submit custom/event template requests approved/rejected by Platform Admin (`/platform/templates/requests/...`), while direct tenant Meta submission/sync aborts `403`.
- Added organization & channel filter controls on `/platform/messages`.

### **P26 — DB-Driven Platform Configuration, Offline DevTools & Hardened CI/CD**
*Commits: `9843b28`, `f19bbb4`, `02dba69`, `f4fe5c9`, `97e099b` | Migration: `s2t3u4v5w6x7`*
- Added `PlatformSetting`, `SubscriptionPlanConfig`, and `platform_config_service.py` so tier rents, quotas, GST rates, commissions, due days, and upload size limits are DB-driven.
- Added `Makefile`, `dev.ps1`, `docs/DEV_TOOLS_GUIDE.md`, `.pre-commit-config.yaml`, `pyproject.toml` (`ruff` + `djlint`), `.sqlfluff`, `scripts/generate_commit_msg.py`, `scripts/merge_prod_env.py`, and serialized `deploy.yml` concurrency group.

### **P27 — Platform ↔ Agency Commercial Contracts & Two-Way Issue Connect**
*Migration: `t3u4v5w6x7y8`*
- Added `AgencyContract`, `AgencyDiscussionThread`, and `AgencyDiscussionMessage` (`TenantScopedMixin`) + `contract_connect_service.py` + `email/agency_contract_pdf.html`.
- Added `#agency-contract` (draft/send/activate & billing sync/terminate + PDF) and `#agency-connect` (categorized discussions linked to contracts/invoices + platform-only internal notes) on `/platform/organizations/<id>`.
- Added `/admin/platform-connect` (`platform_connect_routes.py`) + sidebar & `/admin/billing` cross-links for agency electronic contract sign-off, Contract PDF download, billing alignment view, and two-way platform discussions; extended `seed_recruiter_demo()`.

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
| P23+ | Platform Invoices, Rent/Autopay & Direct Sender Creation | P16, P19 | Out-of-sync invoice/autopay ledger or unencrypted platform-created creds |
| P24 | Itinerary View Gallery & Custom Sample PDF Upload | P20 | Unsafe uploaded sample PDFs or archived templates remaining selectable |
| P25 | Governed Message Template Requests & Ledger Filters | P17, P18 | Bypassing platform review for Meta WhatsApp templates |
| P26 | DB-Driven Platform Config, DevTools & CI/CD Hardening | P19, P23 | Missing baseline DB rows breaking default tax/commission lookups |
| P27 | Agency Contracts, Billing Alignment & Two-Way Connect | P23+, P26 | Draft contract PDF / internal operator note leakage across tenant planes |
| P28–P31 | Per-Tenant Commissions, Staff Helpdesk, Template Variants & Word/`.docx` Contract Signing | P25–P27 | Untrusted `.docx` XML parsing (`defusedxml`) or cross-tenant base-contract leak |
| P32 | Multi-Departure Booking Picker, `TrekComment`, Admin-Permitted Departure Attendance Window & Present-Only Reviews | P20 | Timezone/day drift on attendance window check or `allow_uncompleted` bypassing Present gate |
| P33+ (Planned) | QR/OTP Trailhead Check-In, Per-Participant Attendance, Automated No-Show Credits & Batch Memory Albums | P32 | Race conditions between automated no-show release and waitlist promotion |
