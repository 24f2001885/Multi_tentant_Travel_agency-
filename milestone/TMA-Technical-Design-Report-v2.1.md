# TECHNICAL DESIGN REPORT v2.1: TMA Platform — Multi-Tenant Trekking Management SaaS

*Companion to Project Definition Report v2.1. Supersedes Technical Design Report v2 (`TMA-Technical-Design-Report-v2.md`). Covers the delivered post-P14 enhancements, Phases P15–P23, and the post-P23 database/routing/governance additions (P23+ Platform Billing, P24 Itinerary Views & Sample PDFs, P25 Template Requests, P26 DB-Driven Config & DevTools, and P27 Agency Contracts & Two-Way Connect).*

---

## 1. Introduction & Conventions

- **Runtime & Stack:** Python 3.11+, Flask 3.x monolith, Gunicorn WSGI, PostgreSQL 15+ (`psycopg2-binary`), SQLAlchemy 2.x, Flask-Migrate / Alembic.
- **Naming Conventions:** `snake_case` for variables, functions, columns, files; `PascalCase` for classes; plural `snake_case` tables; RESTful plural endpoints.
- **Tenant Scoping:** All tenant-owned models inherit `TenantScopedMixin` (`organization_id` UUID FK + SQLAlchemy `with_loader_criteria` filter). Platform-global or hybrid default/override models (`message_templates`, `policies`, `itinerary_templates` where `organization_id IS NULL` denotes platform defaults) explicitly handle `NULL` vs. `g.organization_id` scoping in service queries and test isolation explicitly.
- **Opaque Identifiers:** UUID PKs on all v2/v2.1/P15–P23 tables; Hashids encoding (`id_codec`) at HTTP/API boundaries for legacy integer-keyed tables (`users`, `staff_profiles`, `treks`, `bookings`, `payments`, `tickets`, `password_reset_tokens`, `audit_logs`).
- **Code Hygiene Gate (P15):** `ruff`, `flake8`, `compileall`, plus a CI grep gate forbidding `PROMPT FOR LLM IMPLEMENTATION`, `_seed_prompt`, and `# print(f"[DEBUG]` in `app/`, `tests/`, and `migrations/`.

---

## 2. System Architecture

**Monolith + Reverse Proxy:** Single Flask monolith behind Nginx (`nginx/tma_production.conf`) and Gunicorn (`docker-compose.prod.yml`).

**Request & Dispatch Pipeline (v2.1 + P16–P22):**
1. **Host Resolution (`app/tenancy/resolver.py`):** Resolves `g.organization_id` and `g.organization` from `domains`, enforces the platform-vs-tenant host barrier (`PLATFORM_ADMIN_HOST`), handles bare-domain/OAuth host state (`__h_<host>`), and skips host lookup on webhook paths. Verified in CI by the **P19 host-barrier route-map test** iterating `app.url_map.iter_rules()`.
2. **Telemetry (`monitoring_service.py`):** Records per-request and per-route (`request.endpoint`) latency, status buckets (`2xx`–`5xx`), host RAM/CPU/disk, and service health.
3. **Theme Loader (`app/tenancy/theme_loader.py`):** `TenantThemeJinjaLoader` resolves `app/templates/themes/<org.theme>/` when `org.has_feature("custom_themes")` is enabled, using theme-scoped Jinja cache keys.
4. **Outbound Messaging Pipeline (P16–P19):**
   `Caller (App / Campaign / API Key)` → `billing_service.check_quota_and_account()` → `sender_identity_service.resolve_verified_sender()` (**blocks if none verified**) → `template_service.render_sandboxed()` (`SandboxedEnvironment`) → `consent_service.check()` (with critical carve-out) → `provider_adapter` (using decrypted per-tenant credentials) → `MessageLog` write → `usage_service.record_usage()` (`UsageEvent` + `DailyUsageRollup`).
5. **Booking & Concurrency Pipeline (P20):** `Trek` holds timeless trek metadata, itinerary, media, and reviews; `TrekDeparture` holds batch dates, capacity, and price override. `initiate_booking()` and `confirm_payment()` lock the `trek_departures` row via `SELECT ... FOR UPDATE`.
6. **Background Processing (P21):** Heavy WeasyPrint PDF generation (branded cover, headers/footers, watermarks) runs asynchronously via a background worker/job queue (`pdf_jobs` / APScheduler / thread worker) so 1 GB EC2 Gunicorn workers remain responsive.

---

## 3. Flagship Feature: Multi-Tenant Concurrency-Safe Departures, Split Settlement & Metered Dispatch

### 3.1 Re-Derived Booking & Departure Locking (P20)
- `treks` stores plan-level fields (`name`, `description`, `location`, `difficulty`, `duration_days`, `price` base price, `itinerary_layout`, `status`).
- `trek_departures` stores batch-level fields (`id` UUID, `organization_id`, `trek_id`, `batch_code`, `start_date`, `end_date`, `total_slots`, `available_slots`, `price_override`, `assigned_staff_id`, `status`).
- `bookings.departure_id` and `waitlist_entries.departure_id` reference `trek_departures.id` (with `trek_id` retained/indexed for analytics rollups).
- **Locking:** Every initiation and confirmation locks `SELECT * FROM trek_departures WHERE id = :departure_id FOR UPDATE`, checking `available_slots >= booking.slot_count` and mutating `trek_departures.available_slots` atomically. Different departures of the same trek no longer contend on a single lock.
- **Reviews Rollup:** `TrekReview` remains linked to `trek_id` (and optionally `booking_id`/`departure_id`), aggregating ratings across all departures of a trek.

### 3.2 Metered, Sender-Gated Outbound Dispatch (P16–P19)
- `dispatch()` requires an active `TenantSenderIdentity` with `status == 'verified'` for `(organization_id, channel)`. If absent, `dispatch()` **blocks sending**, logs a `MessageLog` entry with `status='failed'` (`error_code='NO_VERIFIED_SENDER'`), and raises/returns a structured failure—never falling back to global platform credentials.
- Before provider dispatch, `SandboxedEnvironment` renders the resolved `MessageTemplate` against an explicit variable whitelist; `billing_service` verifies credits/quota; post-send writes `MessageLog` and `UsageEvent`.

---

## 4. Database Design

### 4.1 Delivered v2.1 Additions (Already in Repo)
- `organizations`: adds `manual_booking_enabled (BOOLEAN)`, `last_invoice_number (INTEGER)`, `theme (VARCHAR(100))`, `subscription_tier (VARCHAR(50))`, `features (JSON)`.
- `users`: adds `profile_picture_filename (VARCHAR(255))`; `terms_accepted_at` nullable until `/complete-account`.
- `treks`: adds `itinerary_layout (VARCHAR(50), DEFAULT 'accordion')`.
- `trek_itinerary_days`: adds `important_points (JSON)`.
- `itinerary_elements`: adds `points (JSON)`.
- `trek_reviews`: `booking_id` nullable; adds `image_url (VARCHAR(500))`.
- `bookings`: adds `total_price (NUMERIC(10,2))`; status includes `'confirmed'`.
- `message_campaigns`: adds `poster_url (VARCHAR(500))`, `provider_template_name (VARCHAR(100))`.
- `message_campaign_recipients`: adds `provider_message_id (VARCHAR(100))`.
- `tenant_backups`: adds `file_size_bytes (BIGINT)`, `backup_type (VARCHAR(20))`.

### 4.2 New — P15: Readable Capabilities
- `capabilities` (extended):
  - `label` (`VARCHAR(120)`, NOT NULL — human-readable title)
  - `group` (`VARCHAR(50)`, NOT NULL — e.g. `'Treks'`, `'Bookings'`, `'Money'`, `'Staff'`, `'Messaging'`)
  - `description` (`VARCHAR(255)`, NOT NULL — plain sentence for role summary)

### 4.3 New — P16: Sender Identities & Encrypted Credentials
- `tenant_sender_identities` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK)
  - `organization_id` (`UUID`, FK → `organizations.id`, NOT NULL)
  - `channel` (`VARCHAR(15)`, CHECK `IN ('email','sms','whatsapp')`, NOT NULL)
  - `kind` (`VARCHAR(30)`, CHECK `IN ('email_from','sms_number','whatsapp_phone_id','whatsapp_waba_id')`, NOT NULL)
  - `value` (`VARCHAR(255)`, NOT NULL — email/domain, E.164 phone, or Meta ID)
  - `status` (`VARCHAR(20)`, CHECK `IN ('pending','verified','revoked')`, NOT NULL, DEFAULT `'pending'`)
  - `default_category` (`VARCHAR(20)`, NULLABLE — `'transactional'|'campaign'|'all'`)
  - `is_default` (`BOOLEAN`, NOT NULL, DEFAULT FALSE)
  - `credentials_encrypted` (`TEXT`, NULLABLE — Fernet-encrypted JSON blob of per-tenant Meta/Twilio/SMTP secrets)
  - `verification_token_hash` (`VARCHAR(128)`, NULLABLE), `verification_metadata` (`JSON`, NULLABLE — SPF/DKIM/WABA check details)
  - `verified_at` (`TIMESTAMPTZ`, NULLABLE)
  - `approved_by_platform_admin_id` (`UUID`, FK → `platform_admins.id`, NULLABLE)
  - `created_at` (`TIMESTAMPTZ`, NOT NULL, DEFAULT now())
  - UNIQUE (`channel`, `kind`, `value`) where `status != 'revoked'`

### 4.4 New — P17: Message Templates & Versioned Policies
- `message_templates` *(organization_id NULLABLE: NULL = platform default)*
  - `id` (`UUID`, PK)
  - `organization_id` (`UUID`, FK → `organizations.id`, NULLABLE, indexed)
  - `event_key` (`VARCHAR(60)`, NOT NULL — e.g. `otp`, `reset_link`, `booking_confirmed`, `booking_cancelled`, `waitlist_offer`, `invoice_issued`, `refund_processed`, `payment_failed`, `staff_approved`, `ticket_reply`, `departure_reminder`, `review_request`, `campaign_custom`)
  - `channel` (`VARCHAR(15)`, CHECK `IN ('email','sms','whatsapp')`, NOT NULL)
  - `locale` (`VARCHAR(10)`, NOT NULL, DEFAULT `'en'`)
  - `subject` (`VARCHAR(200)`, NULLABLE)
  - `body` (`TEXT`, NOT NULL)
  - `variable_schema` (`JSON`, NOT NULL, DEFAULT `'[]'`)
  - `meta_template_name` (`VARCHAR(100)`, NULLABLE)
  - `meta_category` (`VARCHAR(20)`, NULLABLE, CHECK `IN ('utility','marketing','authentication')`)
  - `meta_status` (`VARCHAR(20)`, NULLABLE, CHECK `IN ('pending','approved','rejected')`)
  - `version` (`INTEGER`, NOT NULL, DEFAULT 1)
  - `is_active` (`BOOLEAN`, NOT NULL, DEFAULT TRUE)
  - `created_at` / `updated_at` (`TIMESTAMPTZ`, NOT NULL)
- `policies` *(organization_id NULLABLE: NULL = platform default)*
  - `id` (`UUID`, PK)
  - `organization_id` (`UUID`, FK → `organizations.id`, NULLABLE)
  - `policy_type` (`VARCHAR(30)`, CHECK `IN ('terms','privacy','refund','cancellation','safety_waiver')`, NOT NULL)
  - `version` (`INTEGER`, NOT NULL, DEFAULT 1)
  - `title` (`VARCHAR(150)`, NOT NULL)
  - `content` (`TEXT`, NOT NULL)
  - `is_active` (`BOOLEAN`, NOT NULL, DEFAULT TRUE)
  - `published_at` (`TIMESTAMPTZ`, NOT NULL, DEFAULT now())
- `policy_acceptances` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `user_id` (`INTEGER`, FK → `users.id`), `policy_id` (`UUID`, FK → `policies.id`), `policy_version` (`INTEGER`, NOT NULL), `ip_address` (`VARCHAR(45)`, NULLABLE), `accepted_at` (`TIMESTAMPTZ`, NOT NULL, DEFAULT now())
  - UNIQUE (`user_id`, `policy_id`, `policy_version`)

### 4.5 New — P18: Message Ledger, Retries & Saved Test Recipients
- `message_logs` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK)
  - `organization_id` (`UUID`, FK → `organizations.id`, NOT NULL)
  - `user_id` (`INTEGER`, FK → `users.id`, NULLABLE)
  - `sender_identity_id` (`UUID`, FK → `tenant_sender_identities.id`, NULLABLE)
  - `template_id` (`UUID`, FK → `message_templates.id`, NULLABLE)
  - `campaign_id` (`UUID`, FK → `message_campaigns.id`, NULLABLE)
  - `category` (`VARCHAR(20)`, CHECK `IN ('otp','reset_link','invoice','campaign','offer','booking','waitlist','other')`, NOT NULL)
  - `channel` (`VARCHAR(15)`, CHECK `IN ('email','sms','whatsapp')`, NOT NULL)
  - `recipient_address` (`VARCHAR(255)`, NOT NULL)
  - `status` (`VARCHAR(20)`, CHECK `IN ('queued','sent','delivered','read','failed','dead_letter')`, NOT NULL)
  - `provider_message_id` (`VARCHAR(120)`, NULLABLE, indexed)
  - `error_message` (`TEXT`, NULLABLE)
  - `idempotency_key` (`VARCHAR(100)`, NOT NULL, UNIQUE)
  - `attempt_count` (`INTEGER`, NOT NULL, DEFAULT 1)
  - `max_attempts` (`INTEGER`, NOT NULL, DEFAULT 3)
  - `next_retry_at` (`TIMESTAMPTZ`, NULLABLE)
  - `payload_snapshot` (`JSON`, NULLABLE — sanitized render context for retry)
  - `created_at` (`TIMESTAMPTZ`, NOT NULL, DEFAULT now())
- `saved_test_recipients` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `user_id` (`INTEGER`, FK → `users.id`), `channel` (`'email'|'whatsapp'|'sms'`), `destination` (`VARCHAR(255)`, NOT NULL), `label` (`VARCHAR(80)`, NULLABLE), `created_at` (`TIMESTAMPTZ`)
  - UNIQUE (`user_id`, `channel`, `destination`)

### 4.6 New — P19: Usage Metering, Billing Accounts & Messaging API
- `channel_pricing` *(platform-level)*
  - `id` (`UUID`, PK), `channel` (`'email'|'sms'|'whatsapp'`, NOT NULL), `category` (`VARCHAR(20)`, NOT NULL), `unit_cost` (`NUMERIC(10,4)`, NOT NULL), `currency` (`VARCHAR(3)`, DEFAULT `'INR'`), `effective_from` (`TIMESTAMPTZ`, NOT NULL)
- `tenant_billing_accounts` *(one per organization)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK → `organizations.id`, UNIQUE, NOT NULL)
  - `billing_mode` (`VARCHAR(20)`, CHECK `IN ('plan','credits','postpaid')`, NOT NULL, DEFAULT `'plan'`)
  - `credit_balance` (`NUMERIC(12,4)`, NOT NULL, DEFAULT 0)
  - `monthly_quota_units` (`INTEGER`, NULLABLE)
  - `alert_threshold_percent` (`INTEGER`, NOT NULL, DEFAULT 80)
  - `last_alert_sent_at` (`TIMESTAMPTZ`, NULLABLE)
  - `updated_at` (`TIMESTAMPTZ`, NOT NULL)
- `usage_events` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `message_log_id` (`UUID`, FK → `message_logs.id`, NULLABLE), `api_key_id` (`UUID`, FK → `tenant_api_keys.id`, NULLABLE), `source_system` (`VARCHAR(20)`, CHECK `IN ('app','campaign','api')`, NOT NULL), `channel` (`VARCHAR(15)`, NOT NULL), `category` (`VARCHAR(20)`, NOT NULL), `units` (`INTEGER`, NOT NULL, DEFAULT 1), `unit_cost` (`NUMERIC(10,4)`, NOT NULL), `total_cost` (`NUMERIC(12,4)`, NOT NULL), `created_at` (`TIMESTAMPTZ`, NOT NULL)
- `daily_usage_rollups` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `usage_date` (`DATE`, NOT NULL), `source_system` (`VARCHAR(20)`), `channel` (`VARCHAR(15)`), `category` (`VARCHAR(20)`), `total_units` (`INTEGER`, NOT NULL), `total_cost` (`NUMERIC(12,4)`, NOT NULL)
  - UNIQUE (`organization_id`, `usage_date`, `source_system`, `channel`, `category`)
- `tenant_api_keys` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `name` (`VARCHAR(100)`, NOT NULL), `key_prefix` (`VARCHAR(12)`, NOT NULL), `key_hash` (`VARCHAR(128)`, NOT NULL, UNIQUE), `scopes` (`JSON`, NOT NULL — e.g. `["messages.send","messages.read"]`), `rate_limit_per_min` (`INTEGER`, NOT NULL, DEFAULT 60), `is_active` (`BOOLEAN`, NOT NULL, DEFAULT TRUE), `last_used_at` (`TIMESTAMPTZ`, NULLABLE), `created_by` (`INTEGER`, FK → `users.id`), `created_at` (`TIMESTAMPTZ`)

### 4.7 New — P20: Departures & Itinerary Template Marketplace
- `trek_departures` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK)
  - `organization_id` (`UUID`, FK → `organizations.id`, NOT NULL)
  - `trek_id` (`INTEGER`, FK → `treks.id` ON DELETE CASCADE, NOT NULL, indexed)
  - `batch_code` (`VARCHAR(50)`, NOT NULL)
  - `start_date` (`DATE`, NOT NULL), `end_date` (`DATE`, NOT NULL)
  - `total_slots` (`INTEGER`, NOT NULL, CHECK `total_slots >= 0`)
  - `available_slots` (`INTEGER`, NOT NULL, CHECK `available_slots >= 0 AND available_slots <= total_slots`)
  - `price_override` (`NUMERIC(10,2)`, NULLABLE)
  - `assigned_staff_id` (`INTEGER`, FK → `staff_profiles.id`, NULLABLE)
  - `status` (`VARCHAR(20)`, CHECK `IN ('scheduled','open','closed','completed','cancelled')`, NOT NULL, DEFAULT `'open'`)
  - `created_at` (`TIMESTAMPTZ`, NOT NULL, DEFAULT now())
  - UNIQUE (`trek_id`, `batch_code`)
- `bookings` & `waitlist_entries` *(modified in P20)*:
  - Both gain `departure_id` (`UUID`, FK → `trek_departures.id`, NOT NULL post-migration); active-booking unique index updates to `(user_id, departure_id)` where `status IN ('pending','booked','confirmed')`.
- `itinerary_templates` *(platform curated or tenant private)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK, NULLABLE — NULL = platform catalog), `title` (`VARCHAR(150)`, NOT NULL), `category` (`VARCHAR(50)` — e.g. `'high_altitude'`, `'weekend'`, `'beginner'`), `duration_days` (`INTEGER`, NOT NULL), `description` (`TEXT`, NULLABLE), `structure_json` (`JSON`, NOT NULL — days, elements, points), `price` (`NUMERIC(10,2)`, NOT NULL, DEFAULT 0.00), `is_premium` (`BOOLEAN`, NOT NULL, DEFAULT FALSE), `is_published` (`BOOLEAN`, NOT NULL, DEFAULT TRUE), `created_at` (`TIMESTAMPTZ`)
- `template_purchases` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `template_id` (`UUID`, FK → `itinerary_templates.id`), `purchased_by_user_id` (`INTEGER`, FK → `users.id`), `gateway_order_id` (`VARCHAR(100)`), `payment_id` (`VARCHAR(100)`), `amount` (`NUMERIC(10,2)`, NOT NULL), `status` (`'pending'|'paid'|'failed'`), `created_at` (`TIMESTAMPTZ`)
  - UNIQUE (`organization_id`, `template_id`) where `status='paid'`
- `custom_template_requests` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `requested_by_user_id` (`INTEGER`, FK → `users.id`), `title` (`VARCHAR(150)`, NOT NULL), `brief` (`TEXT`, NOT NULL), `quoted_amount` (`NUMERIC(10,2)`, NULLABLE), `gateway_order_id` (`VARCHAR(100)`, NULLABLE), `delivered_template_id` (`UUID`, FK → `itinerary_templates.id`, NULLABLE), `status` (`'submitted'|'quoted'|'paid'|'delivered'|'cancelled'`), `created_at` (`TIMESTAMPTZ`)

### 4.8 New — P21: Brand Assets & Async PDF Jobs
- `brand_assets` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `asset_kind` (`CHECK IN ('primary_logo','monochrome_logo','favicon','watermark','email_header','pdf_header')`), `storage_path` (`VARCHAR(500)`, NOT NULL), `mime_type` (`VARCHAR(50)`, NOT NULL), `is_active` (`BOOLEAN`, DEFAULT TRUE), `created_at` (`TIMESTAMPTZ`)
- `organizations` *(extended in P21)*:
  - `branding_usage_map` (`JSON`, NOT NULL, DEFAULT `'{}'` — maps `navbar`, `email`, `invoice_pdf`, `itinerary_pdf` to `brand_assets.id`)
  - `pdf_watermark_enabled` (`BOOLEAN`, DEFAULT FALSE), `pdf_watermark_opacity` (`NUMERIC(3,2)`, DEFAULT 0.12), `pdf_watermark_position` (`VARCHAR(20)`, CHECK `IN ('centered','tiled','corner')`, DEFAULT `'centered'`), `apply_watermark_to_invoices` (`BOOLEAN`, DEFAULT FALSE)
- `pdf_render_jobs` *(inherits `TenantScopedMixin`)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `resource_type` (`'itinerary'|'invoice'`), `resource_id` (`VARCHAR(64)`, NOT NULL), `status` (`'queued'|'processing'|'completed'|'failed'`), `output_path` (`VARCHAR(500)`, NULLABLE), `error_message` (`TEXT`, NULLABLE), `created_at` (`TIMESTAMPTZ`), `completed_at` (`TIMESTAMPTZ`, NULLABLE)

### 4.9 New — P22: Ad Slots & Placements
- `ad_slots` *(platform/tenant configurable placements)*
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK, NULLABLE — NULL = platform-wide slot config), `placement` (`CHECK IN ('header','sidebar','in_feed','footer')`, NOT NULL), `source_type` (`CHECK IN ('house_promo','sponsored_trek','ad_network')`, NOT NULL), `title` (`VARCHAR(150)`, NULLABLE), `target_url` (`VARCHAR(500)`, NULLABLE), `image_url` (`VARCHAR(500)`, NULLABLE), `sponsored_trek_id` (`INTEGER`, FK → `treks.id`, NULLABLE), `network_slot_code` (`TEXT`, NULLABLE), `is_active` (`BOOLEAN`, NOT NULL, DEFAULT TRUE), `starts_at` / `ends_at` (`TIMESTAMPTZ`, NULLABLE), `created_at` (`TIMESTAMPTZ`)

### 4.10 New — P23 Extension: Platform-to-Tenant Billing Invoices & Autopay
- `tenant_billing_accounts` *(extended in `p9q0r1s2t3u4`)*:
  - Adds `monthly_rent` (`NUMERIC(12,2)`), `feature_usage_charge` (`NUMERIC(12,2)`), `autopay_enabled` (`BOOLEAN`), `autopay_reference` (`VARCHAR(120)`, NULLABLE), `payment_due_day` (`INTEGER`, DEFAULT 5), `last_billed_period` (`VARCHAR(16)`, NULLABLE).
- `platform_tenant_invoices` *(inherits `TenantScopedMixin`)*:
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `invoice_number` (`VARCHAR(40)`, UNIQUE), `billing_period` (`VARCHAR(16)`), `billing_mode` (`'plan'|'prepaid'|'postpaid'`), `monthly_rent_amount`, `messaging_units`, `messaging_amount`, `feature_usage_amount`, `subtotal_amount`, `gst_amount`, `total_amount`, `paid_amount`, `due_amount`, `due_date` (`DATE`), `status` (`CHECK IN ('pending','autopaid','paid','partial','overdue','void')`), `autopay_deducted` (`BOOLEAN`), `breakdown_json` (`JSON`), `emailed_to`, `emailed_at`, `pdf_path`, `notes`, `created_by_platform_admin_id` (`UUID`, FK → `platform_admins.id`), `created_at`, `updated_at`.
- `platform_billing_transactions` *(inherits `TenantScopedMixin`)*:
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `invoice_id` (`UUID`, FK → `platform_tenant_invoices.id`, SET NULL), `transaction_type` (`CHECK IN ('autopay_deduction','manual_payment','credit_topup','invoice_issued','refund_adjustment')`), `payment_method`, `amount` (`NUMERIC(12,2)`), `status` (`CHECK IN ('success','pending','failed')`), `reference_id`, `description`, `created_at`.

### 4.11 New — P24: Itinerary View Styles, Archiving & Custom PDF Upload
- `itinerary_templates` *(extended in `q0r1s2t3u4v5`)*:
  - Adds `layout_style` (`VARCHAR(64)`, DEFAULT `'accordion'`), `style_notes` (`TEXT`, NULLABLE), `is_archived` (`BOOLEAN`, DEFAULT FALSE).
- `custom_template_requests` *(extended in `q0r1s2t3u4v5`)*:
  - Adds `preferred_layout` (`VARCHAR(64)`, DEFAULT `'custom_pdf'`), `reference_pdf_path` (`VARCHAR(300)`, NULLABLE), `delivered_layout_style` (`VARCHAR(64)`, NULLABLE).

### 4.12 New — P25: Platform-Governed Message Template Requests
- `message_template_requests` *(inherits `TenantScopedMixin`, `r1s2t3u4v5w6`)*:
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `requested_by_user_id` (`INTEGER`, FK → `users.id`), `event_key` (`VARCHAR(64)`), `channel` (`'email'|'sms'|'whatsapp'`), `locale` (`VARCHAR(16)`), `subject`, `body`, `action_button_label`, `action_button_url_var`, `meta_template_name`, `meta_category`, `include_policy_footer` (`BOOLEAN`), `is_custom_event` (`BOOLEAN`), `status` (`'pending'|'approved'|'rejected'`), `reviewer_notes`, `approved_template_id` (`UUID`, FK → `message_templates.id`), `reviewed_by_platform_admin_id` (`UUID`, FK → `platform_admins.id`), `created_at`, `updated_at`.

### 4.13 New — P26: DB-Driven Platform Config & Plan Tiers
- `platform_settings` *(platform-global, `s2t3u4v5w6x7`)*:
  - `id` (`UUID`, PK), `key` (`VARCHAR(80)`, UNIQUE), `value` (`VARCHAR(255)`), `value_type` (`VARCHAR(24)`), `description`, `updated_at`. Keys include `platform_gst_rate_pct`, `booking_gst_rate_percent`, `razorpay_commission_percent`, `monitoring_commission_rate_pct`, `default_monthly_quota_units`, `default_payment_due_day`, `default_alert_threshold_pct`, `max_brand_asset_mb`, `max_campaign_poster_mb`, `max_custom_template_pdf_mb`.
- `subscription_plan_configs` *(platform-global, `s2t3u4v5w6x7`)*:
  - `id` (`UUID`, PK), `tier_key` (`VARCHAR(50)`, UNIQUE), `name`, `badge_color`, `description`, `monthly_rent` (`NUMERIC(12,2)`), `default_monthly_quota_units` (`INTEGER`), `default_features` (`JSON`), `is_active` (`BOOLEAN`), `updated_at`.

### 4.14 New — P27: Agency Contracts & Two-Way Connect Discussions
- `agency_contracts` *(inherits `TenantScopedMixin`, `t3u4v5w6x7y8`)*:
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `contract_number` (`VARCHAR(40)`, UNIQUE — `CTR-YYYY-NNNN`), `title` (`VARCHAR(160)`), `status` (`CHECK IN ('draft','pending_acceptance','active','superseded','terminated','expired')`), `subscription_tier`, `billing_mode` (`'plan'|'prepaid'|'postpaid'`), `billing_cycle` (`'monthly'|'quarterly'|'annual'|'custom'`), `currency` (`VARCHAR(8)`), `monthly_rent` (`NUMERIC(12,2)`), `feature_addon_fee` (`NUMERIC(12,2)`), `setup_fee` (`NUMERIC(12,2)`), `monthly_quota_units` (`INTEGER`), `platform_commission_pct` (`NUMERIC(5,2)`), `payment_due_day` (`INTEGER`), `autopay_required` (`BOOLEAN`), `start_date` (`DATE`), `end_date` (`DATE`, NULLABLE), `auto_renew` (`BOOLEAN`), `notice_period_days` (`INTEGER`), `sla_uptime_pct` (`NUMERIC(5,2)`), `commercial_terms` (`TEXT`), `created_by_platform_admin_id`, `sent_for_acceptance_at`, `accepted_by_user_id`, `accepted_by_name`, `accepted_at`, `termination_reason`, `terminated_at`, `pdf_path`, `created_at`, `updated_at`.
- `agency_discussion_threads` *(inherits `TenantScopedMixin`, `t3u4v5w6x7y8`)*:
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `thread_number` (`VARCHAR(32)`, UNIQUE — `THR-YYYY-NNNN`), `subject` (`VARCHAR(180)`), `category` (`CHECK IN ('billing_dispute','contract_amendment','technical_issue','compliance_kyc','feature_request','general')`), `priority` (`CHECK IN ('low','normal','high','urgent')`), `status` (`CHECK IN ('open','awaiting_agency','awaiting_platform','resolved','closed')`), `contract_id` (`UUID`, FK → `agency_contracts.id`, SET NULL), `invoice_id` (`UUID`, FK → `platform_tenant_invoices.id`, SET NULL), `opened_by_role`, `opened_by_name`, `opened_by_email`, `last_message_at`, `resolved_at`, `created_at`, `updated_at`.
- `agency_discussion_messages` *(inherits `TenantScopedMixin`, `t3u4v5w6x7y8`)*:
  - `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `thread_id` (`UUID`, FK → `agency_discussion_threads.id`, CASCADE), `sender_role` (`'platform_admin'|'tenant_admin'|'system'`), `sender_platform_admin_id`, `sender_user_id`, `sender_name`, `sender_email`, `body` (`TEXT`), `is_internal_note` (`BOOLEAN`, DEFAULT FALSE), `created_at`.

### 4.15 New — P31–P32: Contract Signing/Word Extensions, Departure Attendance Windows & Booked Comments
- `agency_contracts` *(additions in `x7y8z9a0b1c2`)*: `agency_legal_name`, `agency_address`, `agency_signatory_title`, `signing_link_url`, `signed_pdf_path`, `signed_pdf_uploaded_at`, `signed_pdf_uploaded_by`.
- `trek_departures` *(additions in `y8z9a0b1c2d3`)*: `attendance_window_enabled` (`BOOLEAN`, DEFAULT FALSE), `attendance_window_start` (`TIMESTAMPTZ`), `attendance_window_end` (`TIMESTAMPTZ`), `attendance_permitted_by_user_id` (`INT`, FK → `users.id`), `attendance_permitted_at` (`TIMESTAMPTZ`).
- `bookings` *(additions in `y8z9a0b1c2d3`)*: `attendance_status` (`VARCHAR(20)`, `CHECK IN ('pending','present','absent')`), `attendance_marked_at` (`TIMESTAMPTZ`), `attendance_marked_by_user_id` (`INT`, FK → `users.id`), `attendance_note` (`VARCHAR(255)`).
- `trek_comments` *(inherits `TenantScopedMixin`, `y8z9a0b1c2d3`)*: `id` (`UUID`, PK), `organization_id` (`UUID`, FK), `trek_id` (`INT`, FK → `treks.id` CASCADE), `departure_id` (`UUID`, FK → `trek_departures.id` SET NULL), `booking_id` (`INT`, FK → `bookings.id` SET NULL), `user_id` (`INT`, FK → `users.id` CASCADE), `body` (`TEXT`), `created_at`.

---

## 5. REST API & Route Design (v2.1 + P15–P23 Additions)

- **v2.1 Delivered Routes:** Google OAuth (`/login/google`, `/login/google/callback`), Registration OTP (`/verify-registration-otp`, `/resend-registration-otp`), `/complete-account`, `/platform/organizations/<uuid:id>/subscription` & `/payout`, `/platform/monitoring` & `/audit-logs`, `/admin|staff/treks/.../itinerary/layout`, `/trekker/treks/<id>/validate-coupon`, `/treks/<id>/reviews/submit|delete`, `/trekker/settings`, `/trekker/data-export`, `/trekker/account/delete`, `/{role}/profile/picture`, `/terms`, `/privacy`, `/unsubscribe/<token>`.
- **P15:** `GET /admin/roles/<uuid:id>/summary` (plain-English role summary); `GET /staff/profile` renders assigned capability list.
- **P16:** `GET/POST /admin/sender-identities` (request, set default per category); `POST /platform/sender-identities/<uuid:id>/verify|revoke|reassign` & `GET/POST /platform/sender-identities`.
- **P17:** `GET/POST /admin/templates`, `POST /admin/templates/<uuid:id>/preview|test-send|submit-meta|sync-meta`; `GET/POST /platform/templates`, `GET/POST /admin/policies` & `/platform/policies`.
- **P18:** `GET /admin/messages` & `/platform/messages` (tabbed ledger: `all`, `otp`, `reset_link`, `invoice`, `campaign`, `offer`); `POST /admin/messages/<uuid:id>/retry` & `POST /admin/messages/retry-bulk`; `GET/POST/DELETE /admin/saved-test-recipients`.
- **P19:** `POST /api/v1/messages/send` (`Authorization: Bearer <tenant_api_key>`); `GET/POST /admin/api-keys`; `GET /platform/billing` & `/platform/pricing`; `GET /admin/usage`.
- **P20:** `GET/POST /admin/treks/<hashid:id>/departures`; `GET/POST /trekker/departures/<uuid:id>/book`; `GET /admin/itinerary-templates`, `POST /admin/itinerary-templates/<uuid:id>/apply`, `POST /admin/itinerary-templates/<uuid:id>/purchase`, `GET/POST /admin/custom-template-requests`.
- **P21:** `GET/POST /admin/branding/assets`, `GET /admin/pdf-jobs/<uuid:id>/status` (polling/download for async PDF rendering).
- **P22:** `GET/POST /platform/ads` & `/admin/ads` (gated by `ads` entitlement).
- **P23+ / P24–P27 Additions:**
  - *Billing Invoices & DB Config:* `POST /platform/billing/plans/<tier_key>/update`, `POST /platform/billing/settings`, `POST /platform/billing/<uuid:org_id>/update`, `POST /platform/billing/<uuid:org_id>/generate-invoice`, `POST /platform/billing/invoices/<uuid:invoice_id>/collect|email`, `GET /platform/billing/invoices/<uuid:invoice_id>/pdf`, `GET /admin/billing/invoices/<uuid:invoice_id>/pdf`.
  - *Platform Sender Provisioning & Messages Filtering:* `POST /platform/sender-identities` (direct creation + encrypted credentials + verify immediately), `GET /platform/messages` (`organization_id` + `channel` filters).
  - *Itinerary Gallery & Marketplace Admin:* `GET /platform|admin/itinerary-templates/views/<style>/preview`, `POST /platform/itinerary-templates/create`, `POST /platform/itinerary-templates/<uuid:tpl_id>/update|delete`, `GET /platform/itinerary-templates/custom/<uuid:req_id>/pdf` (+ multipart PDF upload on `POST /admin/itinerary-templates/custom-request`).
  - *Governed Message Template Requests:* `POST /platform/templates/requests/<uuid:req_id>/approve|reject`, `POST /platform/templates/<uuid:tpl_id>/meta-submit|meta-sync` (while `/admin/templates/<uuid:id>/meta-submit|meta-sync` fail closed with `403`).
  - *Agency Contracts & Two-Way Connect:* `POST /platform/organizations/<uuid:id>/contracts`, `POST /platform/organizations/<uuid:id>/contracts/<uuid:contract_id>/action` (`send|activate|sync_billing|terminate|update_signing`), `GET/POST /platform/contracts/<uuid:contract_id>/edit`, `POST /platform/contracts/preview-clauses`, `GET /platform/contracts/<uuid:contract_id>/pdf`, `GET /platform/contracts/<uuid:contract_id>/docx`, `POST /platform/organizations/<uuid:id>/connect/threads`, `POST /platform/organizations/<uuid:id>/connect/threads/<uuid:thread_id>/reply|status`; and Tenant Admin `GET /admin/platform-connect`, `POST /admin/platform-connect/contracts/<uuid:contract_id>/accept`, `GET /admin/platform-connect/contracts/<uuid:contract_id>/pdf`, `GET /admin/platform-connect/contracts/<uuid:contract_id>/docx`, `POST /admin/platform-connect/contracts/<uuid:contract_id>/signed-pdf`, `POST /admin/platform-connect/threads`, `POST /admin/platform-connect/threads/<uuid:thread_id>/reply|status`.
  - *P32 Departures, Attendance Windows & Booked Comments:* `GET /trekker/treks/<hashid:trek_id>/book?departure_id=...`, `POST /treks/<hashid:id>/comments/submit`, `POST /admin/treks/<trek_ref>/departures/<uuid:departure_id>/attendance-window`, `GET/POST /admin/treks/<trek_ref>/departures/<uuid:departure_id>/attendance`, `GET/POST /staff/treks/<hashid:trek_id>/departures/<uuid:departure_id>/attendance` (enforces `departures.mark_attendance`, Agency Admin permission, departure calendar date match, and open `[window_start, window_end]` UTC bounds; `403` otherwise).

---

## 6. Security Design

- **Delivered Core:** `TenantScopedMixin`, `@tenant_feature_required`, `@protected_capability_required`, `@requires_capability`, host-only cookies, EXIF stripping, JPEG magic-byte check, CSRF, rate limiting.
- **P15:** Forced password reset (`must_reset_password=True`) enforced on seeded Admin/Platform Admin accounts; CI grep check blocks AI scaffolding.
- **P16:** `credentials_encrypted` uses authenticated symmetric encryption (`cryptography.fernet.Fernet` keyed via `CREDENTIAL_ENCRYPTION_KEY`); decrypted only inside `notification_service` dispatch adapters, never serialized to templates/logs.
- **P17:** `SandboxedEnvironment` (`jinja2.sandbox`) executes template rendering with restricted globals/attributes and explicit context key whitelisting (`variable_schema`), neutralizing SSTI.
- **P19:** `tenant_api_keys` store only SHA-256/HMAC hashes (`key_hash`), never raw secrets after one-time creation; scoped checks enforce `messages.send` and per-key `Flask-Limiter` quotas.
- **P21:** Uploaded SVG `BrandAsset`s are parsed and stripped of `<script>`, `onload`/`on*` event attributes, `<foreignObject>`, and external `javascript:` URIs before storage.
- **P23:** Nightly security swarm targets staging compose only (`STAGING_ALLOWED_HOSTS` guard), failing CI on any cross-tenant leak, host-barrier breach, SSTI, SVG XSS, open redirect, or API key scope bypass.
- **P25 Governance:** Tenant routes `/admin/templates/<id>/meta-submit` and `/meta-sync` abort `403`; all custom message template promotions and Meta WhatsApp submissions pass exclusively through Platform Admin `MessageTemplateRequest` review.
- **P27 Contract & Connect Isolation:** Every `AgencyContract`, `AgencyDiscussionThread`, and `AgencyDiscussionMessage` inherits `TenantScopedMixin` and is covered in `MODEL_FACTORIES` (`tests/isolation/test_tenant_scoping.py`). Draft contract PDFs return `404` on tenant hosts, `thread.public_messages()` never renders `is_internal_note=True` messages to agency admins, and `contract_connect_service.py` stays free of `tenant_bypass` imports.

---

## 7. Frontend Technical Design

- Server-rendered Jinja2 + Bootstrap 5.3.3 + Chart.js + `TenantThemeJinjaLoader` (`glacier_obsidian`, `modern_alpine`) + itinerary layout partials (`_accordion.html`, `_timeline.html`, `_magazine.html`).
- **P22 Front-Page Strip & Ads:** Pure CSS/vanilla-JS accessible photo strip (`prefers-reduced-motion`, explicit pause toggle, `loading="lazy"`, `srcset`, fixed aspect-ratio CSS preventing CLS). `AdSlot` partial rendered solely on `browse.html` and `trek_detail.html`, respecting cookie/marketing consent and `org.has_feature("ads")`.

---

## 8. Third-Party Integration Design

- **8.1 Email / SMS / WhatsApp:** Per-tenant encrypted credentials stored on `TenantSenderIdentity` (P16) override global env vars; `dispatch()` blocks if no verified `TenantSenderIdentity` exists. WhatsApp templates sync with Meta Cloud API (`meta_status`).
- **8.2 Razorpay Route & Marketplace:** Split settlement for bookings (`departure_id` in P20) plus Razorpay orders for `TemplatePurchase` and `CustomTemplateRequest` payments.
- **8.3 Google OAuth 2.0:** Delivered v2.1 flow with multi-tenant host `state` encoding and production HTTPS redirect enforcement.
- **8.4 Google AdSense / Network Tags (P22):** Isolated inside `AdSlot` with domain verification caveats noted in §15.

---

## 9. Infrastructure & DevOps

- **Dev (`docker-compose.yml`), Production (`docker-compose.prod.yml`), Nginx (`nginx/tma_production.conf`), CI/CD (`.github/workflows/test.yml`, `deploy.yml`):** As delivered in v2.1.
- **P21 Memory Safeguard:** Async PDF worker thread/queue avoids concurrent WeasyPrint spikes on 1 GB EC2 (`350m` container cap).
- **P23 Security Swarm Workflow:** `.github/workflows/security-swarm.yml` (nightly cron + manual dispatch) spins up staging compose with two seeded tenants and runs Pytest swarm, Schemathesis, Bandit, `pip-audit`, and OWASP ZAP baseline.
- **P26 Offline DevTools & Hardened CD:** Cross-platform `Makefile` and `dev.ps1` (`docs/DEV_TOOLS_GUIDE.md`), `.pre-commit-config.yaml`, `pyproject.toml` (`ruff` + `djlint`), `.sqlfluff`, `scripts/generate_commit_msg.py`, `scripts/merge_prod_env.py`, and serialized `deploy.yml` concurrency group prevent overlapping EC2 deploys.

---

## 10. Testing Strategy

- **Existing Suites:** `tests/isolation/`, `tests/unit/`, `tests/integration/`, `tests/e2e/` running offline against Postgres.
- **P15–P23 Additions:**
  - P15: CI grep check for AI markers; forced-reset tests for seeded admins.
  - P16: Cross-tenant `TenantSenderIdentity` isolation tests + `dispatch()` block-without-verified-sender tests.
  - P17: `SandboxedEnvironment` SSTI rejection tests + tenant-override resolution + `PolicyAcceptance` versioning tests.
  - P18: 9-step mocked campaign E2E + idempotent retry/dead-letter tests + zero-prefill test-recipient assertions.
  - P19: `UsageEvent`/rollup/quota tests + API key scope/rate-limit tests + **full URL-map host-barrier test**.
  - P20: Re-derived `test_booking_race.py` on `trek_departures` (`FOR UPDATE`) + isolation tests + `TemplatePurchase` tests.
  - P21: SVG sanitization XSS tests + WeasyPrint watermark + async job status tests.
  - P22: Route placement tests (ads absent on login/checkout/payment/error routes) + consent/feature flag gating.
  - P23: Full adversarial swarm suite + ZAP/Bandit/pip-audit/Schemathesis ratchet.
  - P23+–P27: `test_agency_contract_and_connect.py` + `test_platform_agency_contract_connect.py` (contract lifecycle, billing account sync, PDF generation, internal-note redaction, cross-tenant `404` checks), `test_billing_metering_and_api_keys.py` & `test_p19_api_and_billing_routes.py` (platform invoices, Autopay, DB-driven `PlatformSetting`/`SubscriptionPlanConfig`), `test_template_policy_routes.py` (`MessageTemplateRequest` workflow + `403` tenant Meta-submit guard), and `test_p20_departures_templates_routes.py` (view previews, gallery pricing/removal, custom PDF upload).

---

## 11. Business Logic Algorithms

- **Sender Resolution & Dispatch Gate (P16):** Query `TenantSenderIdentity` for `(org_id, channel, status='verified')` matching requested category default or `is_default=True`; if none, abort dispatch and record `MessageLog(status='failed', error_message='No verified sender identity')`.
- **Template Resolution (P17):** Lookup active `MessageTemplate` for `(org_id, event_key, channel, locale)` → fallback to `(NULL, event_key, channel, locale)`. Render inside `SandboxedEnvironment` using only keys declared in `variable_schema`.
- **Retry Backoff & Dead-Letter (P18):** Exponential backoff (`5m`, `15m`, `45m`); re-evaluates `notification_consents` (bypassing marketing block only for critical transactional events); moves to `dead_letter` when `attempt_count >= max_attempts`.
- **Metered Billing Router (P19):** Evaluate `BillingAccount` (`plan` quota or `credits` balance >= `unit_cost`) → dispatch → deduct credits & insert `UsageEvent` + upsert `DailyUsageRollup`.

---

## 12. Error Handling & Logging

- Structured telemetry (`monitoring_service.py`) extended in P19 with per-route (`endpoint`) latency histograms and error rates.
- All sender-identity mutations write to `PlatformAccessLog`; all message retries write to `AuditLog`.

---

## 13. Operational Runbook

Retains v2.1 local/prod setup commands, plus:
- `CREDENTIAL_ENCRYPTION_KEY` required in `.env` / `.env.production` starting P16.
- `flask migrate-treks-to-departures` (or Alembic data migration) in P20 before switching booking locks to `trek_departures`.
- Nightly security swarm executable via `docker compose -f docker-compose.staging.yml ...`.

---

## 14. Technical Dependencies & Licenses (P15–P23 Additions)

| Package | Phase | Purpose | License |
|---|---|---|---|
| `cryptography` | P16 | Fernet symmetric encryption for tenant provider tokens | Apache-2.0 / BSD |
| `dnspython` | P16 | SPF/DKIM DNS record verification for custom email senders | ISC |
| `defusedxml` / `bleach` | P21 | Safe SVG parsing & sanitization | PSF / Apache-2.0 |
| `bandit`, `pip-audit`, `schemathesis` | P23 | Static SAST, CVE audit, OpenAPI fuzzing (dev/CI only) | Apache-2.0 / MIT |

---

## 15. Open Issues & Decisions Pending

- **AdSense Multi-Tenant Domain Approval (P22):** Google AdSense requires domain-level approval; wildcard subdomains vs. tenant custom domains may require per-domain AdSense registration or limiting ad-network slots to verified root/platform domains while using house/sponsored slots everywhere.
- **Channel Unit Pricing (P19):** Operator sets `channel_pricing` rows using live SendGrid/Twilio/Meta rate cards rather than hardcoded estimates.
- **Single-Instance Redis Migration:** Still deferred for distributed rate limiting, telemetry, and APScheduler locking.

---

## 16. Appendix — Environment Variable Reference (v2.1 + P15–P23 Additions)

In addition to all v2.1 variables (`SECRET_KEY`, `DATABASE_URL`, `HASHIDS_SALT`, `BASE_DOMAIN`, `PLATFORM_ADMIN_HOST`, `RAZORPAY_*`, `EMAIL_*`, `WHATSAPP_*`, `TWILIO_*`, `GOOGLE_CLIENT_*`):

```bash
# P16: Symmetric encryption key for per-tenant provider tokens (Fernet base64 32-byte key)
CREDENTIAL_ENCRYPTION_KEY=

# P18: Retry policy defaults
MESSAGE_RETRY_MAX_ATTEMPTS=3
MESSAGE_RETRY_BASE_MINUTES=5

# P21: Async PDF worker
PDF_ASYNC_ENABLED=true

# P22: Ads feature toggle
ADS_GLOBAL_ENABLED=true

# P23: Staging security swarm allowlist
STAGING_ALLOWED_HOSTS=platform.staging.local,tenant0.staging.local,tenant1.staging.local
```
