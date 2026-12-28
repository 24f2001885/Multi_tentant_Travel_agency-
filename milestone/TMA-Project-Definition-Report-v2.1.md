# PROJECT DEFINITION REPORT v2.1: TMA Platform — Multi-Tenant Trekking Management SaaS

*Supersedes Project Definition Report v2 (`TMA-Project-Definition-Report-v2.md`). Incorporates (A) the delivered post-P14 SaaS enhancements, (B) the Phase P15–P23 roadmap, and (C) the post-P23 platform operations, billing/contract governance, and agency collaboration additions (P24–P27 + DevTools/CI hardening).*

---

## 1. Executive Summary

TMA Platform is a multi-tenant Software-as-a-Service (SaaS) product enabling independent trekking companies ("tenants") to operate fully branded trek-booking operations on one shared Flask monolith and PostgreSQL database. Beyond the delivered P7–P14 multi-tenant foundation, v2.1 baseline SaaS/deployment enhancements, and **Phases P15–P23**, the platform now includes **Phases P24–P27** covering itinerary UI/PDF view galleries & agency PDF uploads, Platform-Admin-governed message-template change requests & Meta submission, DB-driven platform configuration & offline devtools, platform-to-tenant monthly rent/invoice/Autopay billing, and formal **Platform ↔ Agency Commercial Contracts & Two-Way Issue Connect** workflows.

---

## 2. Project Objectives

### Delivered v2.1 Baseline Objectives (Post-P14)
- **SaaS Monetization & Entitlements:** Gate tenant features across 4 subscription tiers (`starter`, `growth`, `enterprise`, `custom`) and 8 feature flags managed by Platform Admin.
- **Server-Side Bespoke Tenant Theming:** Support per-tenant Jinja2 theme overrides (`TenantThemeJinjaLoader`) such as `glacier_obsidian` and `modern_alpine`.
- **Frictionless Auth & Compliance:** Google OAuth 2.0, 6-digit email registration OTP, `/complete-account` mobile/T&C gate, and JPEG profile avatars.
- **Trekker Privacy & Rich Trek Content:** Unified `/trekker/settings` hub (JSON data export + permanent account deletion), selectable itinerary layouts (`accordion`, `timeline`, `magazine`), day/event pointers, grouped photo galleries, photo-enabled inline reviews, campaign posters, and AWS EC2 + Nginx + GitHub Actions CI/CD deployment.

### New Roadmap Objectives (Phases P15–P23)
- **Hygiene & Readable Governance (P15):** Enforce `must_reset_password=True` on all seeded default-credential accounts; strip AI scaffolding (`PROMPT FOR LLM IMPLEMENTATION`, commented debug prints, `_seed_prompt` keys) with a CI grep gate; enrich capabilities with human-readable `label`, `description`, and `group` metadata plus plain-English role summaries.
- **Strict Tenant Sender Identity Control (P16):** Enforce verified, Platform-Admin-approved `TenantSenderIdentity` records and encrypted per-tenant Meta/Twilio credentials in `dispatch()`, **blocking sends when a tenant has no verified sender identity** (no shared platform fallback).
- **Event Templates & Versioned Policies (P17):** Map every system event to tenant-overridable, `SandboxedEnvironment`-rendered `MessageTemplate`s (requiring Meta-approved WhatsApp templates for campaigns) and introduce versioned `Policy` records (terms, privacy, refund, cancellation, safety waiver) with a generalized `PolicyAcceptance` ledger.
- **Observability & Reliable Delivery (P18):** Record every outbound attempt in a unified `MessageLog` ledger with UI counts, Consent-aware idempotent retries + dead-letter handling, full E2E campaign verification, and fixing the auto-populated test-number bug via per-user saved test recipients.
- **Metered Billing, Messaging API & Route Integrity (P19):** Meter every send (`UsageEvent` + daily rollups) across app, campaign, and API clients against tenant billing accounts/quotas; expose tenant-scoped Messaging API keys; extend `/platform/monitoring` with per-route latency/errors and an automated host-barrier route-map test.
- **Repeatable Departures & Template Marketplace (P20):** **Split `Trek` (plan/itinerary/reviews) from `TrekDeparture` (dates/slots/price/bookings/waitlist)**, add a curated itinerary-template library, and launch paid premium templates (`TemplatePurchase`) plus a custom-template request workflow.
- **Asset Management & PDF Polish (P21):** Introduce `BrandAsset` (logos, favicon, watermarks, email/PDF headers with SVG sanitization), WeasyPrint PDF watermarks, cover/header/footer polish, and background PDF generation.
- **Front-Page Showcase & Policy-Safe Ads (P22):** Add an accessible, reduced-motion-aware moving photo strip and content-page `AdSlot`s (browse/trek-detail only; starting with house promos and sponsored treks; never on loading/login/checkout/payment/error screens).
- **Adversarial Security Gate (P23):** Run an automated security swarm (Pytest, Schemathesis, OWASP ZAP baseline, Bandit, pip-audit) against a two-tenant staging stack nightly and convert every finding into a permanent isolation test.
- **Platform-to-Tenant Rent, Autopay & Tax Invoicing (P23 Extension):** Extend `TenantBillingAccount` with fixed monthly rent, feature charges, due day, and Autopay mandate tracking; issue downloadable GST tax invoices (`PlatformTenantInvoice`) and maintain an immutable `PlatformBillingTransaction` ledger emailed directly to tenant owners.
- **Direct Platform Sender Creation (`P16` Extension):** Allow Platform Admin to directly provision, configure encrypted credentials for, and immediately verify or assign category defaults on `TenantSenderIdentity` records without waiting for a tenant request.
- **Itinerary View Gallery, Marketplace Controls & Custom PDF Briefs (P24):** Provide live UI/PDF style previews (`accordion`, `timeline`, `magazine`, `pdf_brochure`), marketplace pricing/archiving controls, and custom-template reference PDF upload by agencies.
- **Governed Message Template Requests & Global Filtering (P25):** Route tenant message-template creation and customization through `MessageTemplateRequest` for Platform Admin review/approval, restrict Meta WhatsApp submission/sync strictly to Platform Admin (`403` on direct tenant Meta-submit routes), and support tenant/channel filtering on `/platform/messages`.
- **DB-Driven Platform Settings & Offline DevTools (P26):** Replace hardcoded GST rates, commissions, tier monthly rents/quotas, and upload limits with editable `PlatformSetting` and `SubscriptionPlanConfig` records in PostgreSQL; standardize local lint/test/CI automation (`Makefile`, `dev.ps1`, pre-commit, `djlint`, deploy concurrency & env merge).
- **Agency ↔ Platform Commercial Contracts & Two-Way Connect Hub (P27):** Add formal `AgencyContract` agreements synced automatically into `TenantBillingAccount` and `Organization.subscription_tier` upon acceptance/activation, contract PDF downloads, and threaded two-way `AgencyDiscussionThread` / `AgencyDiscussionMessage` communication (including platform-only internal operator notes) across Platform Admin (`/platform/organizations/<id>`) and Agency Admin (`/admin/platform-connect`).

### Confirmed Decisions & Assumptions
1. **P20 Departures Architecture (Confirmed):** Full `Trek` vs. `TrekDeparture` split rather than batch-cloning, keeping reviews and analytics unified per trek while re-verifying Postgres concurrency locking and cross-tenant isolation.
2. **P16 Sender Identity Policy (Confirmed):** Block outbound sends when a tenant has no verified sender identity for the target channel (no shared platform sender fallback).
3. **AI Scaffolding Removal (Confirmed):** Strip `PROMPT FOR LLM IMPLEMENTATION` docstrings, commented `[DEBUG]` prints, and `_seed_prompt` fixture keys from source/test/fixture code and enforce via CI grep (retaining any required graded AI-usage declaration separately).
4. **PnC Scope (Confirmed):** Policies and Conditions (`Policy` model covering terms, privacy, refund, cancellation, safety waiver) + `PolicyAcceptance`.
5. **AdSense Policy Compliance (Confirmed):** Avoid empty "ads loading" interstitial screens; render `AdSlot`s only on content-rich browse and trek-detail pages, shipping house promos first.
6. **Monitoring & Route Integrity (Confirmed):** Monitor per-route latency/errors and verify platform-vs-tenant host isolation across the entire Flask URL map.
7. **Premium Custom Templates (Confirmed):** Paid template marketplace (`TemplatePurchase`) plus a paid custom-template request/quote/delivery flow.

---

## 3. Scope of Work (v2.1 Complete)

### In-Scope
- **Delivered v2.1 Baseline:** Subscription tiers & 8 feature flags (`tenant_features_service.py`), `TenantThemeJinjaLoader` (`glacier_obsidian`, `modern_alpine`), Google OAuth 2.0, 6-digit registration OTP, `/complete-account`, profile avatars, `/trekker/settings` + JSON export + account deletion, itinerary layouts + day/event points, photo reviews, grouped media gallery, campaign posters + multi-channel composer, live coupon AJAX, `RequestTelemetry`, and AWS EC2/Nginx/CI-CD deployment.
- **P15 — Hygiene & Readable Capabilities:** Forced password reset on seeded accounts (`seed-platform-admin`, `seed-admin`, `create-organization`), AI-scaffolding cleanup + CI grep check, capability `label`/`description`/`group`, grouped role builder, plain-English role summary, staff profile permission list.
- **P16 — Tenant Sender Identities:** `TenantSenderIdentity` (email/SMS/WhatsApp), ownership verification workflows (OTP, SPF/DKIM, Meta WABA check), Platform Admin approve/edit/revoke/reassign + `PlatformAccessLog`, encrypted per-tenant Meta & Twilio credentials, tenant default-per-category selector, strict block in `dispatch()`, cross-tenant isolation tests.
- **P17 — Templates, Triggers & Policies:** Canonical event catalog, `MessageTemplate` (tenant override → platform default, Meta template sync & approved-only campaign selector), starter action-button library with preview/test-send, `SandboxedEnvironment` rendering with whitelisted variables, versioned `Policy` + `PolicyAcceptance` ledger + template policy footers.
- **P18 — Message Log, Retry & Campaign Verification:** `MessageLog` ledger (`otp`, `reset_link`, `invoice`, `campaign`, `offer`, `booking`, `waitlist`, `other`), "Messages Sent" analytics & filtered tabs, single/bulk UI retries (idempotency keys, backoff, max attempts, dead-letter, consent re-check, audit logging), 9-step mocked E2E campaign test, and replacing auto-filled test mobile (`+916394843151` bug) with empty-by-default per-user `SavedTestRecipient` list.
- **P19 — Usage Metering, Billing, Messaging API & Monitoring:** `UsageEvent` + daily rollups (`app`/`campaign`/`api`), tenant `BillingAccount` (plan/credits/postpaid, quotas, threshold alerts, admin-managed channel price table, monthly statement), tenant-scoped `ApiKey` + `/api/v1/messages/send` calling `dispatch()`, per-route latency/error telemetry, and automated host-barrier route-map test.
- **P20 — Departures & Itinerary Template Library:** `TrekDeparture` split (dates, slots, price override, status) with `Booking`/`WaitlistEntry`/`confirm_payment()` migrated to `departure_id` and Postgres `FOR UPDATE` re-verified; curated platform `ItineraryTemplate` library (deep-copy apply); `TemplatePurchase` via Razorpay + `itinerary.use_templates` capability + custom-template request workflow (`CustomTemplateRequest`).
- **P21 — Branding, Watermarks & PDF Polish:** `BrandAsset` (`primary_logo`, `monochrome_logo`, `favicon`, `watermark`, `email_header`, `pdf_header`, SVG sanitization, EXIF strip), per-use branding form, WeasyPrint watermark (opacity, position, toggle) on itinerary/invoice PDFs, cover page + branded headers/footers + page numbers, async background PDF rendering job.
- **P22 — Front Page, Moving Photo Strip & Ad Slots:** Accessible `TrekMedia` photo strip (hover zoom/caption, pause button, `prefers-reduced-motion`, lazy loading, `srcset`, reserved height), `AdSlot` abstraction (`header`, `sidebar`, `in_feed`, `footer`) with house promos, sponsored treks, and ad network on browse/trek-detail only, behind consent and `ads` feature flag.
- **P23 — Security Swarm & CI Gate:** Nightly CI adversarial suite (Pytest + Schemathesis + OWASP ZAP baseline + Bandit + pip-audit) against a 2-tenant staging stack covering route×role×host matrix, ID guessing, webhook tampering, cookies/rate limits, SSTI, SVG XSS, open redirects, sender spoofing, and API key scope abuse.
- **P23+/P24–P27 — Commercial Governance, Config, Template Approvals & Agency Connect:**
  - *P23 Billing Invoices & P16 Sender Creation:* `PlatformTenantInvoice`, `PlatformBillingTransaction`, monthly rent + Autopay + owner invoice email/PDF controls on both `/platform/billing` and `/platform/organizations/<id>`; direct sender-identity provisioning in `/platform/sender-identities`.
  - *P24 Itinerary Gallery & Sample PDF:* Built-in UI/PDF view gallery previews, template `layout_style`/`is_archived`, Marketplace create/price/remove, and agency reference PDF upload on `CustomTemplateRequest`.
  - *P25 Governed Message Template Requests:* `MessageTemplateRequest` workflow (pending/approved/rejected) with Meta submission/sync gated strictly to Platform Admin; `/platform/messages` tenant + channel filtering.
  - *P26 DB-Driven Platform Config & DevTools:* `PlatformSetting` & `SubscriptionPlanConfig` DB tables (`platform_config_service.py`), plus `Makefile`, `dev.ps1`, pre-commit hooks, `djlint`, `.sqlfluff`, `scripts/merge_prod_env.py`, and serialized `deploy.yml` concurrency.
  - *P27 Agency Contracts & Two-Way Connect:* `AgencyContract` (linked to `TenantBillingAccount` + Contract PDF + agency electronic sign-off), `AgencyDiscussionThread` & `AgencyDiscussionMessage` (contract/invoice-linked threads, public vs. platform-internal notes) inside `/platform/organizations/<id>` and `/admin/platform-connect`.

---

## 4. User Personas (Updated for P15–P27)
- **Platform Admin:** Governs tenants, subscription tiers & DB-driven plan pricing/settings (`PlatformSetting`, `SubscriptionPlanConfig`), **sender identity provisioning/verification/revocation**, platform default templates/policies, **`MessageTemplateRequest` approvals & Meta submission**, curated/custom itinerary templates (including agency PDF review), **monthly rent/Autopay/platform tax invoices**, **agency contracts & billing sync**, **direct two-way agency issue discussions** (including internal notes), per-route telemetry, and nightly security gates.
- **Tenant Admin:** Configures org branding (`BrandAsset`), policies, approved sender identities per category, billing quotas/invoices & API keys, **reviews/accepts `AgencyContract` terms & PDFs**, **opens/replies on direct Platform Connect issue threads** (`/admin/platform-connect`), requests custom message templates (`MessageTemplateRequest`), custom roles (grouped readable UI), departures, purchased/custom itinerary templates (with sample PDF upload), ad slots/sponsored placements, and message logs/retries.
- **Trek Staff:** Views their own plain-English permissions in Profile; authors treks/departures using entitled itinerary templates (`itinerary.use_templates`); manages departures, campaigns (using Meta-approved templates), and message logs within assigned capabilities.
- **Trekker:** Accepts versioned policies (`PolicyAcceptance`), browses moving photo strips and departure dates on unified Trek pages, books specific `TrekDeparture` batches, shares reviews rolled up to the parent `Trek`, and controls consents/data export/erasure.

---

## 5. Functional Requirements (P15–P23 Summary)
- **5.1 Hygiene & Forced Reset (P15):** `seed-platform-admin`, `seed-admin`, and `create_organization()` set `must_reset_password=True`; CI fails on leftover AI prompt scaffolding or commented debug prints in production/test code.
- **5.2 Sender Identity Enforcement (P16):** `dispatch()` resolves senders exclusively from verified `TenantSenderIdentity` rows (`status='verified'`) and decrypted tenant credentials; missing verified identity raises a structured blocked/failed delivery without falling back to global env senders.
- **5.3 Sandboxed Templates & Policies (P17):** All transactional and campaign messages resolve `MessageTemplate` (tenant override → platform default) and render via `SandboxedEnvironment` with explicit variable schemas; campaigns restrict WhatsApp selection to `meta_status='approved'`. `PolicyAcceptance` records `(user_id, policy_id, version, accepted_at)`.
- **5.4 Message Ledger, Retries & Test Recipients (P18):** Every send writes a `MessageLog` entry; dead-letter occurs after `max_attempts`; retries enforce consent + critical carve-out + idempotency key; campaign test-send uses per-user `SavedTestRecipient` records (never pre-filling `current_user.mobile_number`).
- **5.5 Metering, Billing & Messaging API (P19):** Billing router checks `BillingAccount` balance/quota → verifies `TenantSenderIdentity` → dispatches → writes `UsageEvent` and updates `DailyUsageRollup`. API keys authenticate `/api/v1/messages/send` with scoped permissions and rate limits.
- **5.6 Departures & Template Marketplace (P20):** `Trek` holds timeless content, reviews, and itinerary; `TrekDeparture` holds `start_date`, `end_date`, `total_slots`, `available_slots`, `price_override`, and `status`. Booking concurrency locks `trek_departures` row via `FOR UPDATE`.
- **5.7 Brand Assets & Async PDFs (P21):** `BrandAsset` enforces mime/size checks and strips scripts from SVGs; PDF jobs render off the request thread with watermark overlays.
- **5.8 Photo Strip & Ad Slots (P22):** `AdSlot` serves house promos / sponsored treks / network tags exclusively on `public.browse` and `public.trek_detail` when consented and enabled.
- **5.9 Security Swarm (P23):** Automated adversarial scan runs against staging compose only (allowlisted hosts), turning every failure into a regression test in `tests/isolation/`.
- **5.10 Platform Invoicing & DB Config (P23+/P26):** Monthly rent + messaging usage + feature add-ons + DB-configured GST (`platform_gst_rate_pct`) aggregate into `PlatformTenantInvoice` PDFs with optional Autopay deduction and immutable `PlatformBillingTransaction` entries; tier rents, quotas, GST rates, commissions, and max upload sizes read live from `SubscriptionPlanConfig` and `PlatformSetting`.
- **5.11 Governed Template Requests & Itinerary Previews (P24–P25):** Tenants submit `MessageTemplateRequest`s for platform approval before activation or Meta submission (`403` on direct tenant Meta-submit); agencies upload reference PDFs with `CustomTemplateRequest` and preview all itinerary UI/PDF styles before applying or buying.
- **5.12 Agency Contracts & Two-Way Connect (P27 & P31):** Activating or agency-accepting an `AgencyContract` supersedes prior active contracts and synchronizes `TenantBillingAccount` + `Organization.subscription_tier`; `AgencyDiscussionThread` lets Platform Admin and Agency Admin track contract/invoice/technical discussions while isolating `is_internal_note=True` messages strictly to Platform Admin. Contracts support pre-written Jinja variable clauses tailored per agency, Word `.docx` round-trip editing, any existing contract selectable as a Base Contract (`xyz` vs `abx`), external PDF signing URLs, and signed PDF archives.
- **5.13 Departure Batch Picking, Booked Comments, Departure-Day Attendance Window & Verified-Attendee Reviews (P32):**
  - **Multi-Departure Booking Selection:** Public/Trekker detail (`trek_detail`) and booking checkout (`booking_review`) expose every scheduled `TrekDeparture` batch (e.g., 1 Jan, 15 Feb), updating unit price (`price_override`), remaining slots, and coupon validation per selected batch (`departure_id`).
  - **Booked Trekkers Comment & Prep Section (`TrekComment`):** Unlocked immediately once a trekker holds an active/completed booking (or by assigned staff/admin) for pre-trip questions and batch coordination.
  - **Admin-Permitted Departure-Day Attendance Window:** Staff can mark `Booking.attendance_status` (`present`/`absent`/`pending`) ONLY when: (1) Staff possesses capability `departures.mark_attendance` and assignment to the trek, (2) Agency Admin explicitly enabled the window on that departure, and (3) current time matches the trip departure calendar date (`start_date`) within the configured `[window_start, window_end]` hours.
  - **Strict Verified-Attendee Reviews & Photos:** `TrekReview` submissions (rating, comments, and trail photos) and post-completion review invitation emails (`complete_trek_bookings`) are restricted strictly to bookings marked **`Present`** (`attendance_status == 'present'`); non-attending or `absent` bookings are rejected at service and route boundaries.
- **5.14 Proposed Future Departure & Check-In Roadmap (P33+):** Trailhead QR/OTP boarding passes inside the attendance window, partial per-participant group attendance (`BookingParticipant`), automated no-show credit vouchers / waitlist backfill, departure-scoped trail albums & completion certificates (PDF), and attendance-driven guide payouts.

---

## 6. Non-Functional Requirements
- **Security:** `SandboxedEnvironment` SSTI prevention; encrypted-at-rest per-tenant provider tokens (Fernet/AES using app encryption key); SVG XSS sanitization; strict host-barrier route-map verification; automated Bandit, `pip-audit`, Schemathesis, and ZAP gates.
- **Performance & Memory (1 GB EC2):** Heavy WeasyPrint PDF rendering offloaded from synchronous web workers to background worker/queue; lazy-loaded front-page photo strip with reserved aspect-ratio boxes (zero CLS).
- **Compliance:** Strict tenant sender ownership (Meta WABA / SPF-DKIM / OTP); Google AdSense publisher-content and domain compliance; GDPR/DPDP export, erasure, and versioned `PolicyAcceptance`.

---

## 7. Development Phases & Dependencies (P15–P23)

| Phase | Focus | Depends On |
|---|---|---|
| **v2.1 Delivered Baseline** | SaaS tiers/features, `theme_loader`, Google OAuth/OTP, `/trekker/settings`, itinerary layouts/points, photo reviews, campaign posters, AWS EC2/Nginx/CI-CD | P7–P14 |
| **P15** | Hygiene, forced password change on seeded accounts, AI-scaffolding CI gate, human-readable capability catalog & summaries | v2.1 Baseline |
| **P16** | `TenantSenderIdentity`, platform admin verification/control, encrypted per-tenant Meta/Twilio creds, strict send blocking | P15 |
| **P17** | Event catalog, `MessageTemplate` (`SandboxedEnvironment`, Meta template sync), starter library, versioned `Policy` & `PolicyAcceptance` | P16 |
| **P18** | `MessageLog` ledger, "Messages Sent" UI, idempotent retries/dead-letter, 9-step campaign E2E, `SavedTestRecipient` fix | P17 |
| **P19** | `UsageEvent` + daily rollups, `BillingAccount`/quotas/statements, tenant Messaging API keys, per-route monitoring + host-barrier route-map test | P18 |
| **P20** | `Trek` vs. `TrekDeparture` split (migration + locking re-validation), curated itinerary templates, `TemplatePurchase` + custom template requests | v2.1 Baseline (independent; migrate early) |
| **P21** | `BrandAsset` (SVG sanitization), per-use asset selectors, PDF watermarks & cover/header/footer polish, background PDF jobs | P20 (for departure/itinerary PDFs) |
| **P22** | Moving `TrekMedia` photo strip (reduced-motion, pause, lazy/`srcset`), content-safe `AdSlot`s (house/sponsored/network) | P21 |
| **P23** | Adversarial security swarm (Pytest, Schemathesis, ZAP, Bandit, pip-audit) & nightly CI isolation ratchet | P15–P22 |
| **P23+ / P24** | Platform-to-tenant invoices, rent/Autopay tracking, itinerary UI/PDF view gallery, marketplace pricing/archiving, agency sample PDF upload | P19, P20 |
| **P25** | `MessageTemplateRequest` platform approval/Meta governance workflow & `/platform/messages` tenant/channel filtering | P17, P18 |
| **P26** | `PlatformSetting`, `SubscriptionPlanConfig` DB config engine, offline DevTools (`Makefile`, `dev.ps1`), & CI/CD hardening | P19, P23 |
| **P27** | `AgencyContract` (billing-synced contracts + PDF + electronic sign-off) & two-way `AgencyDiscussionThread` Connect hub | P23+, P26 |
| **P28–P31** | Tenant commissions/bulk tiers (`TenantPlatformSetting`), Staff Platform Helpdesk, tenant template branch variants (`m1`/`m1.1`), & Word `.docx`/Base Contract PDF signing workflows | P25–P27 |
| **P32** | Multi-departure date booking UI, `TrekComment` booked-trekker discussion, departure-day Agency-Admin-permitted Staff attendance window (`departures.mark_attendance`), & Present-only `TrekReview`/photo gate | P20, P10 |
| **P33+ (Planned)** | QR/OTP trailhead check-in passes, per-participant group attendance, automated no-show vouchers, departure memory albums, completion certificates PDF, & guide payout settlement | P32 |
