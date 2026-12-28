# UI/UX DESIGN PLAN v2.1: TMA Platform — Multi-Tenant Trekking Management SaaS

*Companion to Project Definition Report v2.1 and Technical Design Report v2.1. Supersedes UI/UX Design Plan v2 (`TMA-UIUX-Design-Plan-v2.md`). Incorporates the delivered post-P14 enhancements, Phases P15–P23, and the post-P23 Platform/Agency governance UI additions (P23+–P27).*

---

## 1. Design Principles

1. **Color carries meaning, not decoration.** Core reference tenant frontend and Platform Admin console maintain accent-for-actions and semantic badge discipline; bespoke server-side tenant themes (`glacier_obsidian`, `modern_alpine`) and tenant `BrandAsset`s (P21) customize brand identity while preserving badge semantics (§6) and WCAG 2.1 AA contrast (§8).
2. **Role-distinct shells, theme-overrideable consumer surfaces.** Four shells: **Platform Admin**, **Tenant Admin**, **Trek Staff**, and **Trekker / Public Visitor** (supporting `TenantThemeJinjaLoader` overrides when `custom_themes` is entitled).
3. **Status, entitlements, and sender verification are always visible.** Extends always-visible badge discipline to Subscription Tiers, Feature Locks (`errors/feature_locked.html`), Itinerary Layouts, **Sender Identity status** (`pending`/`verified`/`revoked`), **Meta Template status** (`pending`/`approved`/`rejected`), **Message Delivery & Dead-Letter states**, and **Departure batch states**.
4. **Mobile-first, Bootstrap-native.** Bootstrap 5.3.3 + Bootstrap Icons 1.11.3, responsive offcanvas sidebars, and CLS-safe responsive media strips (P22).
5. **Density matched to job-to-be-done.** Platform Admin provides high-density cross-tenant governance (subscriptions, sender identities, billing statements, per-route telemetry, ad config); Trekker surfaces stay focused and conversion-oriented.
6. **The UI reflects both readable RBAC capabilities and SaaS entitlements.** Capabilities render with human-readable `label`, `description`, and `group` sections (raw key in tooltip only, P15); Staff see their own plain-English permissions in Profile.
7. **The platform boundary is visually absolute.** Platform Admin uses `base_platform.html` (`#0B1120` + `#7C3AED`) and never shares tenant chrome.

---

## 2. Wireframe Reference

**Platform Admin Console (`base_platform.html` + `sidebar_platform.html`):**
- Fixed 250px dark slate sidebar (`#0B1120`) with violet accent (`#7C3AED`).
- Groups: Dashboard, Organizations (list, onboard, detail w/ Subscription & Feature Entitlements + Route/GST/Theme + domains + **Agency Owner Connect Desk + `#agency-contract` + `#tenant-billing` Invoices/Autopay + `#agency-connect` Issue Discussions**), **Sender Identities (P16 + direct Platform creation)**, **Platform Templates, Policies & `MessageTemplateRequest` Approval Queue (P17/P25)**, **Messages Sent Ledger (P18, filterable by org/channel)**, **Billing, Quotas, DB Plan Configs, Settings, Channel Pricing & Platform Invoices (P19/P23+/P26)**, **Itinerary View Gallery, Marketplace Controls & Custom Sample PDFs (P20/P24)**, **Ad Slots Manager (P22)**, Monitoring (business + per-route latency/error telemetry + infra), Backups, Audit Trail, Profile & Settings.

**Tenant Admin & Trek Staff (`sidebar_admin.html` / `sidebar_staff.html`):**
- Sticky 260px dark sidebar + mobile offcanvas; header shows org name, role badge, and active subscription tier badge; locked entitlement items display `bi-lock-fill`.
- Admin additions (P15–P27): **Sender Identities**, **Templates & Policies** (custom template requests routed for platform approval P25), **Messages Sent** (sub-tabs: All, OTP, Reset link, Invoice, Campaign, Offers + single/bulk retry), **Usage & API Keys** (with Platform Billing Invoices, Autopay History & Contract cross-link P23+/P27), **Platform Connect & Contract (`/admin/platform-connect`, P27)**, **Departures & Itinerary Templates / View Previews / Custom Sample PDF Upload (P20/P24)**, **Branding & PDF Watermarks**, **Ad Placements**.
- Staff sidebar renders strictly the intersection of `has_capability(...)` and `org.has_feature(...)`; Staff Profile includes a **"My Permissions"** plain-English card (P15).

**Trekker & Public/Anonymous Visitor (`navbar_trekker.html` + `_footer.html`):**
- Sticky top navbar with tenant logo/custom `BrandAsset` (P21), circular user avatar, `Browse Treks`, and Trekker links (`My Bookings`, `Tickets`, `Settings`).
- **Front Page (P22):** Hero + **Moving Photo Strip** (sourced from approved `TrekMedia`, hover zoom/caption, explicit pause button, `prefers-reduced-motion` support, reserved height) + Featured Treks.
- **Browse & Trek Detail (P22):** Content-safe `AdSlot` placements (`header`, `sidebar`, `in_feed`, `footer` — never on login, checkout, payment, or error pages); Trek Detail displays parent plan info, selectable itinerary layout (`accordion`/`timeline`/`magazine`), grouped gallery, rolled-up photo reviews, and **Departure Batch Picker (P20)** showing each `TrekDeparture`'s dates, slots, and price override.

---

## 3. Information Architecture (Sitemap)

### 3.1 Public / Shared
- Landing / Home (themeable, moving photo strip P22)
- Trek Browse / Filter (`/treks`, `/browse` — `AdSlot` placements P22)
- Trek Detail (`/treks/<hashid:id>` — departure batch selector P20, itinerary layout + PDF export, grouped gallery, inline photo reviews, `AdSlot` P22)
- Trek Reviews List (`/treks/<hashid:id>/reviews`)
- Legal & Versioned Policies (`/terms`, `/privacy`, policy views P17) & One-Click Unsubscribe (`/unsubscribe/<token>`)
- Login (Email/Password + Google OAuth), Register (Email/Password + Google OAuth), Verify Registration OTP, Complete Account, Forgot/Reset/Forced Password Change (enforced on first login for seeded admins P15)
- Cookie Consent Banner (with ad/marketing consent P22), Sitewide Footer + Request-a-Call Modal, Generic Error & Feature Locked (`errors/feature_locked.html`)

### 3.2 Platform Admin *(Structurally outside every tenant)*
- Dashboard
- Organizations (List, Onboard, Detail w/ Subscription Entitlements + Route/GST/Theme + Domains + **Agency Contract & Billing Alignment `#agency-contract` + Monthly Billing/Autopay/Invoices `#tenant-billing` + Connect & Issue Discussions `#agency-connect`**, Org Audit Viewer)
- **Sender Identities Control Plane (P16 + Direct Creation)** — create with encrypted creds or review pending requests (OTP/SPF-DKIM/WABA checks), approve, edit, revoke, reassign
- **Platform Default Templates, Policies & `MessageTemplateRequest` Approvals (P17/P25)** — starter library + global policy defaults + tenant custom-template approval & Meta submit/sync
- **Global Messages Sent Ledger (P18 + Filters)** — cross-tenant delivery observability filtered by organization/channel & retry tracking
- **Billing, Channel Pricing, DB Plan Tiers, Platform Settings & Monthly Invoices (P19/P23+/P26)**
- **Curated Itinerary View Gallery, Marketplace Pricing/Archive & Custom Sample PDF Fulfillment Queue (P20/P24)**
- **Platform Ad Slots Manager (P22)**
- **Monitoring (P13 + P19)** — GMV, per-route latency/error rates, service health, RAM/CPU/disk
- Backups Console, Global Audit Trail, Platform Profile

### 3.3 Tenant Admin
- Dashboard, Reports, Audit Log, Call Requests Queue, Tickets
- Trek Management (Create/Edit w/ Layout selector, Itinerary Builder w/ `important_points` & event `points`, Grouped Media Manager) + **Departures Manager (P20)**
- **Itinerary Template Picker, Premium Marketplace & Custom Template Request (P20)**
- Staff Management & **Roles & Capabilities (P15)** — grouped checkboxes (`Treks`, `Bookings`, `Money`, `Staff`, `Messaging`), plain-English **"What can this role do?"** summary screen
- User Management, Bookings List/Detail, Payments List/Detail
- **Sender Identities & Category Defaults (P16)**
- **Message Templates (Sandboxed Preview/Test-Send, Meta Sync) & Versioned Policies (P17)**
- **Messages Sent Ledger & Failed Message Retries (P18)** — tabs: All, OTP, Reset link, Invoice, Campaign, Offers; single/bulk retry
- **Campaign Composer (P11/v2.1/P17/P18)** — multi-channel draft, poster upload/URL, audience segment, Meta-approved template selector, per-user **Saved Test Recipients** picker (starts empty, no personal prefill bug)
- **Usage, Quotas, Platform Invoices & Messaging API Keys (P19/P23+)** — with invoice PDF download & link to active contract
- **Platform Connect & Contract (`/admin/platform-connect`, P27)** — billing alignment summary, pending contract review/electronic acceptance + Contract PDF download, active/past contract ledger, and two-way issue discussion threads with Platform Operator
- **Branding Assets, Usage Map & PDF Watermark Settings (P21)**
- **Ad Placements Config (P22)** (entitlement-gated)
- Entitlement-Gated Modules: Coupons, Manual Booking Settings & Sign-Off Queue, Refund Policy, Backups
- Admin Profile & Avatar Upload

### 3.4 Staff *(Capability-gated & feature-entitled)*
- Staff Dashboard, Assigned Trek / Departure Manage, Participants, Create Trek, Trek Content Editor, **Itinerary Template Apply (`itinerary.use_templates`, P20)**, Manual Booking Creation, Tickets (thread), Campaign Composer (with Meta-approved templates & Saved Test Recipients), Pending Approval / Forced Password Change, Staff Profile (avatar upload + **"My Permissions"** plain-English summary P15).

### 3.5 Trekker
- Browse Treks / Dashboard (shared), Trek Detail (shared — select a **Departure Batch** P20)
- Group Booking Review / Checkout (live coupon AJAX + **PolicyAcceptance** checkpoint when policy versions update P17)
- Payment & Payment Result
- My Bookings & Booking Detail (GST invoice PDF, PoC contact, tiered/force-cancel refund)
- Tickets (list/raise/thread)
- **Unified Settings Hub (`/trekker/settings`):** Profile (+ JPEG avatar), Notifications (consents & channels), Saved Data & Privacy (JSON export), Security (password change), Delete Account (erasure)

### 3.6 Trek Content *(Embedded inside Trek Create/Edit & Staff Content Manager)*
- Itinerary Display Layout Switcher (`accordion`, `timeline`, `magazine`)
- Structured Day & Event Builder (`important_points`, event `points`) + **Apply Curated/Purchased Itinerary Template (P20)**
- Branded & Watermarked Itinerary PDF Export (async job status/download P21)
- Photo Gallery & Groups Manager (`[Group]` tags + filter pills)

---

## 4. Key User Flows (v2.1 + P15–P23)

### 4.1 Registration, Email OTP, Google OAuth & Forced Password Reset
1. Standard registration validates E.164 mobile + versioned `PolicyAcceptance` (T&C, Privacy, P17) → 6-digit Email OTP verification (`/verify-registration-otp`) → account active.
2. Google OAuth preserves originating tenant host in `state` and routes incomplete users through `/complete-account`.
3. Seeded default-credential accounts (`PlatformAdmin`, Tenant `Admin`, and newly created admins) land on `/forced-password-change` (`must_reset_password=True`) on first login (P15).

### 4.2 Core Transaction Flow (Departure Batch Selection + Comments + Attendance Gate + Verified Reviews)
1. Visitor opens Trek Detail → sees all **Scheduled Departure Batches** (`1 Jan`, `15 Feb`, etc., with dates, remaining slots, and price override) → selects a batch (`Book This Date`) or chooses batch in Group Booking Review (`/trekker/treks/<id>/book?departure_id=...`).
2. Group Booking Review dynamically updates per-person price, remaining slots, and AJAX coupon discount for the chosen batch and locks `trek_departures` via `SELECT ... FOR UPDATE`.
3. Once a trip is booked, **Booked Trekkers Comment & Prep Discussion** (`#booked-comments`) unlocks for pre-trip questions and guide responses.
4. On the **departure date**, Agency Admin enables the departure's **Attendance Window** (`start_time`–`end_time`) and staff (`departures.mark_attendance`) opens **Attendance Roll Call** (`/staff/treks/<id>/departures/<dep_id>/attendance`) to mark booked trekkers `Present` or `Absent` (locked outside the permitted departure-day window).
5. **Verified Attendee Reviews & Photos (`#reviews`)** unlocks exclusively for trekkers marked **`Present`**, while `Pending` and `Absent` reservations see clear lock status and cannot post reviews or trail images.

### 4.7 Future Departure & Attendance UX Roadmap (P33+)
- **Boarding QR Pass Modal:** Embedded QR/PIN card in Booking Detail scanned by Staff inside the attendance sheet.
- **Per-Participant Check-In Drawer:** Toggle individual party members `Present` / `Absent` and tag individual trip photos per member.
- **Batch Memory Album & Completion Certificate:** Downloadable branded expedition certificate PDF and curated photo reel unlocked post-attendance.

### 4.3 Sender Identity Verification & Sandboxed Campaign Dispatch (P16–P18)
1. Tenant Admin requests a `TenantSenderIdentity` (email domain, SMS number, or Meta WABA/Phone ID) + encrypted credentials → Platform Admin verifies ownership (OTP / SPF-DKIM / Meta API) and marks `verified`.
2. Tenant Admin picks default verified senders per category; `dispatch()` blocks sending if none is verified.
3. Author creates a campaign, selects an audience segment and an **approved** WhatsApp `MessageTemplate`, selects or adds a recipient in **Saved Test Recipients** (empty by default), runs test-send, launches, and monitors delivery receipts / retries failed messages in **Messages Sent**.

### 4.4 Itinerary Template Marketplace & Custom Template Request (P20)
1. Tenant Admin/Staff browses free curated or paid premium `ItineraryTemplate`s; paid templates purchase via Razorpay (`TemplatePurchase`) and unlock in the trek editor (`itinerary.use_templates`).
2. Clicking **Apply Template** deep-copies days/elements into the trek's itinerary.
3. For bespoke itineraries, Tenant Admin submits a **Custom Template Request** brief → Platform Admin quotes → Tenant pays → Platform delivers into the tenant's template library.

### 4.5 Branding, Watermarked PDFs & Front-Page Ads (P21–P22)
1. Tenant Admin uploads `BrandAsset`s (sanitized SVG / EXIF-stripped raster) and maps them to Navbar, Email, Invoice PDF, and Itinerary PDF, configuring watermark opacity/position.
2. Async PDF renderer builds cover page, headers/footers, page numbers, and watermark overlays.
3. Front page displays the accessible moving `TrekMedia` strip; `browse` and `trek_detail` render `AdSlot` placements (house promos first, then sponsored treks / network tags).

### 4.6 Platform <-> Agency Contract, Billing Sync & Direct Issue Connect (P23+–P27)
1. **Contract Issuance & Billing Sync:** Platform Admin drafts/issues an `AgencyContract` from `/platform/organizations/<id>#agency-contract` (pre-filled from DB tier pricing & current billing account), setting tier, billing mode/cycle, monthly rent, feature fee, commission %, quota, due day, SLA, and commercial clauses, and optionally attaches a Contract PDF.
2. **Agency Sign-Off:** Agency Admin sees a highlighted **Contract Awaiting Acceptance** banner in `/admin/platform-connect` (linked from `/admin/billing` and sidebar), previews the PDF, confirms signatory name, and clicks **Accept & Activate** — which atomically sets the contract `active`, supersedes any prior contract, and aligns `TenantBillingAccount` + `Organization.subscription_tier`.
3. **Monthly Platform Invoicing:** Platform Admin generates monthly `PlatformTenantInvoice` PDFs (Rent + Messaging Usage + Feature Add-ons + DB GST %), collects via Autopay or manual settlement, and emails the PDF directly to the tenant owner.
4. **Two-Way Issue Discussions:** Either Platform Admin (`/platform/organizations/<id>#agency-connect`) or Agency Admin (`/admin/platform-connect#discussions`) opens a categorized thread linked to an optional contract or invoice and exchanges replies; Platform Operators may toggle **Internal Note Only** for operator-private notes never exposed to the tenant.

---

## 5. Screen Inventory

**Public/Shared:** Landing (photo strip), Browse (`AdSlot`), Trek Detail (departure picker, layouts, gallery, inline photo reviews, `AdSlot`), Trek Reviews, Policy Pages (`/terms`, `/privacy`), Unsubscribe, Login/Register (Google OAuth), Verify OTP, Complete Account, Forgot/Reset/Forced Password Change, Cookie Consent, Footer + Request-a-Call Modal, Generic Error, Feature Locked.

**Platform Admin:** Dashboard, Organizations (List/Onboard/Detail w/ Subscriptions, **`#agency-contract`**, **`#tenant-billing`**, **`#agency-connect`**), **Sender Identities**, **Platform Templates, Requests & Policies**, **Global Messages Sent**, **Billing, DB Plan Configs, Settings & Channel Pricing**, **Itinerary View Gallery & Custom PDF Queue**, **Ad Slots**, Monitoring (business + per-route telemetry + infra), Backups, Audit Trail, Profile.

**Tenant Admin:** Dashboard, Treks + **Departures**, **Itinerary Templates / View Previews / Marketplace / Custom Requests w/ Sample PDF Upload**, Staff, Roles & Capabilities (grouped + **Role Summary**), Users, Bookings, Payments, **Sender Identities**, **Templates (Requests) & Policies**, **Messages Sent & Retries**, **Campaigns** (poster, Meta-approved templates, **Saved Test Recipients**), **Usage, Platform Invoices & API Keys**, **Platform Connect & Contract (`/admin/platform-connect`)**, **Branding Assets & PDF Watermarks**, **Ad Placements**, Coupons, Manual Booking Settings & Queue, Refund Policy, Call Requests, Reports, Audit Log, Backups, Profile.

**Staff:** Dashboard, Assigned Trek/Departure Manage, Participants, Create Trek, Trek Content Editor (w/ Template Apply), Manual Booking, Tickets (thread), Campaign Composer, Pending Approval, Profile (w/ **My Permissions**).

**Trekker:** Browse, Trek Detail (departure batch selector), Group Booking Review, Payment, Payment Result, My Bookings, Booking Detail, Leave Review, Tickets (list/raise/thread), Unified Settings Hub (Profile/Avatar, Notifications, Privacy/JSON Export, Security, Delete Account).

---

## 6. Status Badge Convention

Carries forward all v1/v2/v2.1 badges plus P16–P21 additions:

| Domain | State | Color / Hex |
|---|---|---|
| **Sender Identity** | Pending | Warning (`#D97706` / `#FDF3E3`) |
| | Verified | Success (`#16A34A` / `#E7F6EC`) |
| | Revoked | Danger (`#DC2626` / `#FBE9E9`) |
| **Meta Template** | Pending / Approved / Rejected | Warning / Success / Danger |
| **Message Log** | Queued / Sent / Delivered / Read / Failed / Dead Letter | Neutral / Info / Success / Success / Danger / Dark-Danger |
| **Departure Status** | Scheduled / Open / Closed / Completed / Cancelled | Info / Success / Neutral / Primary / Danger |
| **Custom Template Request** | Submitted / Quoted / Paid / Delivered / Cancelled | Neutral / Warning / Info / Success / Danger |
| **PDF Render Job** | Queued / Processing / Completed / Failed | Neutral / Info / Success / Danger |
| **Platform Invoice** | Pending / Paid / Autopaid / Overdue / Void | Warning / Success / Success / Danger / Neutral |
| **Template Request** | Pending / Approved / Rejected | Warning / Success / Danger |
| **Agency Contract** | Draft / Pending Acceptance / Active / Superseded / Terminated | Neutral / Warning / Success / Neutral / Danger |
| **Connect Thread** | Open / Awaiting Agency / Awaiting Platform / Resolved / Closed | Info / Warning / Primary / Success / Neutral |

---

## 7. Style Guide Basics

- **Reference Tenant Frontend:** `#1F4FD8` primary accent, `#14161A` dark sidebar, `Bitter` headings + `Inter` UI/body, Bootstrap 5.3.3.
- **Platform Admin Console:** `--platform-sidebar-bg: #0B1120`, `--platform-accent: #7C3AED`, `--platform-accent-soft: #F1E9FE`.
- **Built-in Themes:** `glacier_obsidian` (`#00F5D4` / `#FF6B35`), `modern_alpine`.
- **Tenant `BrandAsset` Overrides (P21):** Tenants map dedicated assets per surface (Navbar, Email, Invoice PDF, Itinerary PDF) and watermark settings without changing semantic badge hues.

---

## 8. Accessibility & Responsiveness

- WCAG 2.1 AA across all shells and built-in themes.
- **P22 Photo Strip:** Honors `@media (prefers-reduced-motion: reduce)` by disabling auto-scroll animation; provides an explicit keyboard-accessible Pause/Play toggle, `alt` captions, `loading="lazy"`, `srcset`, and explicit container aspect ratios/heights to keep Cumulative Layout Shift (CLS) near zero.
- **P22 Ad Slots:** Clear "Sponsored" / "Advertisement" labels, `aria-label` landmarks, and zero interference with keyboard focus or checkout/auth flows.
