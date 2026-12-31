# Deployment entry point for PaaS hosts that only support a root Dockerfile
# built from the repository (CranL, and others with the same constraint).
#
# It deliberately does NOT build the monorepo. The Nuxt production build peaks
# above 4 GB and is OOM-killed on a small app plan, so the image is built by
# .github/workflows/publish-image.yml on a GitHub runner and merely pulled here.
#
# Consequences of that split, in order of how likely they are to bite:
#
#   1. Every push to main redeploys this file, but the code only changes when
#      the pin below does. Run the publish workflow first, then push the pin;
#      that push is the deploy. A digest pin makes that explicit; `latest`
#      quietly deploys whatever was published last.
#   2. This is the `prod-lite` variant: no embedded Postgres or Redis. The host
#      must provide both, plus S3 for uploads — hosts without a persistent
#      volume lose container-local data on every redeploy.
#   3. The image serves on port 80 behind its bundled Caddy, not 3000.
#
# See docs/DEPLOY_CRANL.md for the full deployment procedure.

# Published 2026-12-31 from commit bfdc1f90, tag 2.6.0.
# One account with Labib: people arrive signed in, and Labib's apps are kept in a
# workspace of their own. New pages are black and white with light blue and can start
# from seven ready screens; pages already made keep their colours. The interface is black
# and white by default. See docs/LABIB_ACCOUNT.md and docs/PAGE_VIEW.md.
# **Migrations 0028 and 0029, additions only.** New environment variable:
# JADAWEL_LABIB_PUBLIC_KEY (empty turns the account link with Labib off).
# Previous deployment pin (2.5.0):
# sha256:9613b258198e871119c0ef95cd7c52db1fdbc3d32f7244ad42b3e97606e64607.
#
# Previously published 2026-12-31 from commit 929433a5, tag 2.5.0.
# Viewers are read-only, automations can go back to a step, start another workflow and
# add or update many rows. See docs/RELEASE_VIEWER_AND_STEPS.md for what to check and
# how to roll back.
# **Migrations, additions only.** No environment changes.
# Previous deployment pin (2.4.0):
# sha256:58fd5fe4bd23ebf7acb1a1ae10d75acd5f80fed62c18bbd513c3208336a476c6.
#
# Previously published 2026-12-31 from commit 73df2d1e, tag 2.4.0.
# Browser sign-in for AI apps, undo of AI changes, interactive HTML pages, undo and
# trash in the application builder, retry and wait in automations, dashboard filters
# and an email queue. See docs/RELEASE_STAGES_2_5.md for what to check and how to
# roll back.
# **Migrations, additions only.** No required environment changes.
# Previous deployment pin (2.3.29):
# sha256:e9b55fc5a56414e760fc0467b00d66beea5b97b312ea452fd7cbc4263cb77092.
#
# Previously published 2026-12-30 from commit 6fa7b291, tag 2.3.29.
# The security pass: Baserow's fixes from 2.3 to 3.0, the fork's own findings and
# updated dependencies. See the first section of PATCHES.md, and
# docs/RELEASE_STAGE_1.md for what to check and how to roll back.
# **No migrations, no required environment changes.**
# Previous deployment pin (2.3.28-media-cache):
# sha256:3a4eb55aa6b832975465de7410d061a71f4756f508bb1f2f74a76f12965088be.
#
# Previously published 2026-12-06 from commit c069ef97, tag 2.3.28-media-cache.
# The bundled Caddy now sends Cache-Control on uploaded media, so a browser
# keeps photos instead of revalidating each one on every visit: user files get
# a year and `immutable` (their names carry the content's SHA-256), thumbnails
# 30 days, and only on 2xx/304 answers. Exports and imports are unchanged.
# **No migrations, no environment changes.**
# Previous deployment pin (2.3.27-packed-chunks):
# sha256:8bbe4cc5a1432341d12efc34a7486d9f963b71403293b3433b8e2ad8e77b2899.
#
# Previously published 2026-11-10 from commit 82ec1f99, tag 2.3.27-packed-chunks.
# The client is packed into 23 files instead of 225, so a page preloads about
# 15 instead of ~90-110. CranL's edge drops its cache within minutes, and with
# nothing cached it fails every request once about 60 arrive together, which
# broke page loads between warm-ups. A first visit downloads ~0.6 MB more
# (gzipped) because code that was lazy now comes up front; it still runs only
# when first used. Checked locally: signup, onboarding, grid view, admin pages,
# Arabic RTL. **No migrations, no environment changes.**
# Previous deployment pin (2.3.26-no-prefetch):
# sha256:9117d1e917686339cac8931207de44cfa2a24e7cd6e78344e0d85e1b4dac0a60.
#
# Previously published 2026-11-10 from commit 5cd31baa, tag 2.3.26-no-prefetch.
# Pages stop carrying 53 <link rel="prefetch"> hints for chunks a later
# navigation might need. A hard refresh requested them all at once with the
# ~90 files the page loads, and CranL's edge answers one address with 429 past
# roughly 100 simultaneous requests (Chrome logged each as a CORS error, since
# the edge's 429 has no CORS header). A lazy chunk now loads when first needed.
# **No migrations, no environment changes.**
# Previous deployment pin (2.3.25-edge-cacheable-assets):
# sha256:49fe6025d3cdb9f2b1fd240a184f313df19d3bdd959e976721e98a1d2cd89fe0.
#
# Previously published 2026-11-09 from commit e6699451, tag 2.3.25-edge-cacheable-assets.
# Fixes pages failing to load with 429s and 504s on /_nuxt files. The app's
# i18n-language cookie made CranL's edge skip its cache, so all ~150 chunks of
# a page load went through to Node. The bundled Caddy now serves /_nuxt and
# /fonts from disk with Access-Control-Allow-Origin: *, so NUXT_APP_CDN_URL can
# point the page at a host without that cookie, which the edge caches
# (docs/DEPLOY_CRANL.md). **No migrations. Environment: set
# NUXT_APP_CDN_URL=https://jadawel-org-sudtap.cranl.net on CranL; unset, the
# image behaves as before.**
# Previous deployment pin (2.3.24-org-setup-themed-bar):
# sha256:25380e367ae09b90f7ee6e6b24a6d6f737e69dddfb97d2488de2b6288783c58b.
#
# Previously published 2026-10-13 from commit 0bcbe2d3, tag 2.3.24-org-setup-themed-bar.
# Admin -> Organizations sets an organization up in one step: owner, members,
# seats and a workspace, everyone added at once with no invitation to accept;
# emails without an account get one, with a temporary password shown once
# (docs/PAYMENT_ORGTEAM_ADMIN_MANUAL.md). Every page now has the theme-coloured
# top bar My dashboards had, level with the sidebar's top; All workspaces puts
# Create workspace on it and the tools sit in its corner on every page. On the
# workspaces homepage the name at the top of the sidebar opens the menu.
# **No migrations, no environment changes.**
# Previous deployment pin (2.3.23-feature-access-templates):
# sha256:1e55cf50371395a8ffc4db0b212c5bb9247a1924dd72b6dec0ed92b0c8d15e32.
#
# Previously published 2026-10-04 from commit 248eff6b, tag 2.3.23-feature-access-templates.
# Admin -> Settings -> Feature access opens automations, applications and Sanad
# to every user or to invited email addresses (docs/FEATURE_ACCESS.md). Staff
# keep all three; with nothing set they stay staff-only, as before. Anyone else
# is refused on the server when creating an automation or an application, or
# installing a template that holds one. The template catalog grows from 6 to 36
# with Saudi editions of fifteen templates (docs/SAUDI_TEMPLATES.md).
# **Migration: arabase 0024_feature_access (two new tables). No environment
# changes.** The first start imports the 30 new templates during migration:
# a local boot of this image on a copy of the pre-release data was healthy
# after about 4 minutes, peaking under 1 GB.
# Previous deployment pin (2.3.22-app-wide-tools):
# sha256:87b2068b2130eda93a5e51263bafec156d88066ce6c12b262532b729506761f1.
#
# Previously published 2026-10-03 from commit 4d00b7c0, tag 2.3.22-app-wide-tools.
# The tools menu (top right) covers the whole system: it is on the workspaces
# homepage, recently viewed and a new Members page (/members: every workspace
# with its members, also in the workspaces sidebar); Invite asks which
# workspace to invite to. The workspace page's sections stretch with the
# window. Fixes an intermittent hydration mismatch on "Viewed … ago" labels
# and drops the tools button's clipped tooltip.
# **No migration. No environment changes.**
# Previous deployment pin (2.3.21-workspace-settings):
# sha256:54b0d3add1e47ac1d0277d37211459c9c0081b283a80f5960ea5f217bfc7964d.
#
# Previously published 2026-10-02 from commit 870ec24e, tag 2.3.21-workspace-settings.
# The workspace boxes on the homepage lose their "Settings" button, which
# opened an empty modal: Jadawel has no workspace settings pages, and the
# workspace menu (⋮) already shows Settings only when one exists.
# **No migration. No environment changes.**
# Previous deployment pin (2.3.20-baserow-2.4):
# sha256:4975c2d35bc016db360e1e6ff127855ec216352c0b175206ce2507eb1a05ff3a.
#
# Previously published 2026-10-02 from commit f699b49b, tag 2.3.20-baserow-2.4.
# Seven Baserow 2.4 features (docs/UPSTREAM_2_4_PORT.md): the "Your workspaces"
# homepage with recently viewed, and a workspace page that reads Overview, Items,
# Dashboard, Templates and API; images in rich text cells; workflows started by
# inbound email (hidden until JADAWEL_INBOUND_EMAIL_* is set, and it needs a mail
# host with port 25, which CranL does not route); a Response step that answers the
# HTTP caller; stopping a running workflow; Group By rows dragged between groups
# and a Columns layout; Data Sync run history. The sidebar name now leads to the
# homepage. Security: the Caddyfile serves workflow replies with
# `sandbox; frame-ancestors 'self'` so their HTML never runs as this origin.
# **Migrations: core 0118-0120, database 0214-0216, automation 0030-0032,
# integrations 0031-0032 (new tables, columns and an index; additive). The
# previous image does not expect the new NOT NULL columns, so a rollback after
# migrating needs the database backup taken before this deploy.** Optional
# environment: JADAWEL_AUTOMATION_WORKFLOW_RESPONSE_TIMEOUT_MAX_SECONDS (default
# 20) and JADAWEL_INBOUND_EMAIL_* (off unless set); nothing is required.
# (2.3.19-baserow-2.4, from 54f7520e, was published but never deployed: CI
# caught a hydration mismatch on automation workflow pages and workspace search
# doubling its queries; both are fixed here.)
# Previous deployment pin (2.3.18-faster-loads):
# sha256:02db3c7f3b26b0c00367996a3ef913b0eaa3dad320c4599eae92a86c1e1f57de.
#
# Previously published 2026-10-01 from commit 76fa6d2d, tag 2.3.18-faster-loads.
# Page loads: the browser now takes translations from the build's cached JS
# chunks instead of /_i18n/*/messages.json, which CranL's CDN forces to
# no-cache — that was ~1.1 s on every load and refresh (Arabic, then the
# English fallback, back to back). The in-app logo went from 188 KB to 3.6 KB
# and is inlined. Security: uvicorn no longer writes the realtime socket's
# ?jwt_token= into the log (redacted), security.txt's Canonical lost its double
# slash, CI actions are pinned to commit SHAs. Measurements in
# docs/PERFORMANCE_2026-10-01.md. **No migration. No environment changes.**
# Previous deployment pin (2.3.17-security-audit):
# sha256:082e15441952b97b8b5b2888ab57c951da79de2eb17374c5301257644b1dabe6.
#
# Previously published 2026-09-30 from commit d096a849, tag 2.3.17-security-audit.
# Applies the 2026-09-30 security audit (reports in security-reports/): backend
# dependency bumps — PyJWT 2.15.1 (CVE-2026-102268 CRITICAL + 5 HIGH), anyio
# 4.15.1 (CVE-2026-63374 CRITICAL), httpx2/httpcore2 2.13.1 — the tarfile
# "data" filter on backup-restore extraction, the Cross-Origin-Opener-Policy
# header and /.well-known/security.txt in the bundled Caddy (nginx recipe in
# parity), and the Secure flag on the i18n-language locale cookie. Backend
# gates: 868 arabase/fork tests green, locale check 100%. **No migration.**
# No environment changes; setting JADAWEL_ENABLE_SECURE_PROXY_SSL_HEADER=yes on
# the host is still recommended (Secure cookies + Django HSTS).
# Previous deployment pin (2.3.16-my-dashboards):
# sha256:e2be23e2e30feb04a2cd7daf584e6a637382579422d93fdc886fac931db960b5.
#
# Previously published 2026-09-30 from commit 3ea8df50, tag 2.3.16-my-dashboards.
# Adds "My dashboards" (لوحاتي), a personal page above "My settings" in the user
# menu: a gallery of dashboards gathered from the user's own workspaces (also
# from a dashboard's header, "Add to My dashboards") or by public link, on this
# server or another Jadawel server. A protected link asks for its password
# before it is added; a link here keeps access until the owner changes the
# password (only its hash is kept), another server's password is kept sealed
# with SECRET_KEY to renew that server's token. Every read is checked again, so
# losing access or a revoked link shows on the card. Other servers are fetched
# under the webhook outbound rules (JADAWEL_WEBHOOKS_*: no private addresses,
# https only, 10 s, 5 MB); password guesses share JADAWEL_DASHBOARD_AUTH_RATE.
# **Migration: arabase.0023 (SavedDashboard table; additive).** No environment
# changes. (2.3.15-my-dashboards, from 7519cf26, was published but never
# deployed: it failed the strict Arabic locale and lint checks.)
# Previous deployment pin (2.3.14-app-automation-redesign):
# sha256:c7ddbf74c58556da9873444f925b425d1b509d2500747e6606983c9ac1fa81e2.
#
# Previously published 2026-09-28 from commit 80af51ec, tag 2.3.14-app-automation-redesign.
# Redesigns applications and automations like the dashboards. Applications: the
# page is edited in a browser window on a canvas with device frames, an element
# gallery grouped by purpose, an empty-page state with quick starts, one-click
# box styles; five ready-made themes (new apps start from the Jadawel theme in
# their creator's language), a page direction setting, Arabic text in Inter
# falls back to IBM Plex Sans Arabic. Automations: an empty workflow starts
# from 15 recipes (every event and step, Slack included) or an event; steps
# are grouped and named in plain words, cards are numbered and coloured with a
# "Needs setup" pill, a readiness bar leads to the next step to finish. Sanad
# applies theme presets and box styles. Fixes the unreadable "Last published",
# an untranslated not-found page and literal Arabic in automations.
# **Migration: builder.0071 (page_direction on the page theme, default auto;
# additive).** No environment changes.
# Previous deployment pin (2.3.13-dashboard-redesign):
# sha256:b49f3a435a09ca736dfb262b67523babc2dc68ec82040ea39112d5c0ec32f300.
#
# Previously published 2026-09-28 from commit c96a4bea, tag 2.3.13-dashboard-redesign.
# Redesigns dashboards: no box around the board, a 12-column grid (existing
# widgets are rescaled so they look the same), drag to move and a snapping
# corner handle to resize in edit mode, a widget gallery grouped by purpose,
# refresh with the time of the last update, and one frame for every widget.
# Key numbers are formatted and sized to their card; progress says On track /
# At risk / Target met and gains a gauge; charts add horizontal bar and area
# and a doughnut total; lists render cells by type; upcoming dates is an
# agenda. New text widget (section heading, note, callout) and per-widget
# appearance (colour, icon, number format). Riyal amounts show the official
# Saudi riyal sign (U+20C1) instead of ر.س. Sanad builds with all of it, and
# can build Form views with a new forms skill. Also: Page view share no longer
# crashes and its bar drops Filter and Sort; Sanad's tools are split by domain;
# token counts are kept for models that report reasoning tokens; Sanad meters
# usage per workspace against an optional monthly budget.
# **Migrations: dashboard.0005 (rescales widget sizes ×4/×2, adds
# `appearance`; reversible), arabase.0021 (Sanad budget and usage tables),
# arabase.0022 (text widget, new chart and progress styles).** Optional new
# environment: JADAWEL_SANAD_MONTHLY_TURN_LIMIT / _TOKEN_LIMIT — leave unset,
# Sanad stays unlimited.
# Previous deployment pin (2.3.12-sanad):
# sha256:89ffdfe1a8d4b41862e20a10d976a5c8023a6dfb573a85bc9d0eebf431471a12.
#
# Previously published 2026-09-27 from commit 9cc6b376, tag 2.3.12-sanad.
# Adds Sanad (سند), the in-app AI assistant, for instance administrators only.
# It builds tables, fields, formulas, views, automations, builder apps,
# dashboards and Page views, loads expert skills on demand, pauses for approval
# before deleting or publishing, and follows the user's interface theme. AI
# provider keys (OpenAI, Claude, Ollama, OpenRouter; Mistral off) are managed
# in Admin -> Settings; environment keys still work. Sanad's turns run on
# threads in the web process, not Celery, so they no longer stall automations
# on the single worker. The builder and automation app types are offered to
# administrators. Fixes: builder preview 404 on the home page, dashboard
# counts and percentages returned as True or text, and Sanad-built forms now
# offer linked-table fields. An empty Page view shows the MCP prompt to every
# editor, with an MCP setup button when none exists, and Sanad to admins.
# **Migrations: arabase.0019 (Sanad chats) and arabase.0020 (AI provider
# settings)**, both additive. No environment changes.
# Previous deployment pin (2.3.11-mcp-restructure):
# sha256:eb58ae8d44585de5b4f77743c131e50829a6f04778066d87aa03dbf4703b4b8a.
#
# Previously published 2026-09-26 from commit 35ac4472, tag 2.3.11-mcp-restructure.
# Restructures MCP protection (one vault interface for Redis and PostgreSQL,
# policy and artifact code split by responsibility; an approved page feed
# drops from 60 to 35 queries) and fixes what it found. Changing page HTML
# now requires permission to edit the view, a permission check no longer
# fails open, an unknown endpoint is 404 instead of 500, a publish answers
# 200 instead of 201, and protection failures on page paths answer 423
# instead of 500. The endpoint wizard's select-all and review step are fixed.
# Also: workspace stats no longer count tables a guest was never granted, a
# restore can no longer be pointed at the live database through URL query
# parameters, and the stale plugin build/lib copies are gone from the image.
# **No migration.** No environment changes.
# Previous deployment pin (2.3.10-mcp-db-vault):
# sha256:2c0552658f9a7b8de8f44475197871420d21a387afb8ee1894082420e9bcf24d.
#
# Previously published 2026-09-24 from commit 180b3e21, tag 2.3.10-mcp-db-vault.
# Makes MCP protected fields work with no setup: mask tokens are kept in the
# app's PostgreSQL instead of a dedicated Redis that production never had, and
# the fingerprint key is derived from SECRET_KEY unless a keyring is set. Every
# protected row read had been failing with PROTECTION_UNAVAILABLE. Protecting
# a field is now on by default and refused while the vault is not ready, and
# MCP errors carry a fixed explanation for the calling model.
# **Migration: arabase.0018** (additive: token table and reason choices).
# No environment changes; existing MCP protection values keep working.
# Previous deployment pin (2.3.9-logo-mcp-prompt):
# sha256:76fd4dad292ca5e835d2278592dfb7f4946f0b42cb84470100ef47c701ec6899.
#
# Previously published 2026-09-22 from commit 053c7750, tag 2.3.9-logo-mcp-prompt.
# Applies the approved transparent Jadawel logo to the shared product logo
# component and to transactional email, and collapses the MCP settings tabs
# (Claude, Cursor, Codex, Others) into the single bilingual AI-agent prompt
# they all described. The prompt box wraps long lines so the secret endpoint
# URL stays inside it, and every copy action falls back to a hidden textarea
# when the browser Clipboard API is unavailable, as it is over plain HTTP.
# **No migration.**
# Previous deployment pin (2.3.8-table-access):
# sha256:a8f8707b19a4b1d1ed1d50d6a223edf3a3df117c4ab3d33e3831e0c34c5acd8b.
#
# Previously published 2026-09-18 from commit da77d64d, tag 2.3.8-table-access.
# Adds table-scoped guest access: a GUEST workspace member reaches only the
# tables they were granted, invited through the standard workspace invitation
# flow from the new "Table access" tab in the workspace settings.
# Previous deployment pin (2.3.8-theme-boot-no-flash):
# sha256:7b00d5320e4d2606054744516197b5c10b65945fd3217c61173b2b1a76d5c8c0.
#
# 2.3.8-theme-boot-no-flash was published 2026-09-16 from commit 0fb12bbe and
# applies the interface theme before first paint to prevent a flash of the
# previous palette during startup.
# Previous deployment pin (2.3.7-white-theme-20260916):
# sha256:1f89d8fe78f43f86c5ce987c7445f394d6db5b8de2925df4d49a604d406a5ec4.
#
# 2.3.7-white-theme-20260916 aligned the white-theme workspace chrome.
# Previous deployment pin (2.3.6-billing-orgs-bundled):
# sha256:120dfcc493bed6435b499f7128d9c076817ae1aacd7701bce245116c7abc2533.
#
# 2.3.6-billing-orgs-bundled added the billing and organization Python packages,
# migrations, and Nuxt modules. The 2.3.5 image omitted these standalone plugins.
# Previous image pin (2.3.5-billing-orgs, incomplete plugin packaging):
# sha256:8e865d52238db1e1f1abbb794e26f6dd0023b5e848653e035da10775a9194d53.
# Previous deployment pin (2.3.4-kanban-grouping-dropdown):
# sha256:b17643feb1d24daa98921b7de1dc1cc35c6d01cb77b62558f8f16a73b5a5089d.
#
# The 2.3.4 deployment kept the kanban board's grouping-field dropdown at a
# full 240px width in the empty state instead of collapsing to icon width.
# Previous deployment pin (2.3.3-refresh-performance):
# sha256:6e95488e08c9fd2cfe47aa401468e0ea63a28cfd3cfc4693724fe5db8da2b725.
#
# Previously published 2026-09-06 from commit 274e7e2, tag 2.3.3-refresh-performance.
# Caches bundled translations across reloads and loads workspace/application
# startup data concurrently, including all changes through 2.3.2.
#
# Previously published 2026-09-03 by publish-image.yml from commit ca0573c (dependency
# updates), tag 2.9.18-deps-updates, digest
# sha256:4b6dfe69ae44c09bb43a07656ef0c32fd97acdcf09f88ad68963516e2eec38b5.
#
# 2.9.18-deps-updates carries the nine dependency updates verified by the
# 2026-09-03 regression gate on main: pyotp 2.10.0, typing-extensions 4.16.0,
# psycopg2-binary 2.9.12, cryptography 50.0.1, pytest-cov 7.1.0, tiptap
# extension-gapcursor 3.30.5, form-data 4.0.6, posthog-js 1.422.5 and
# vue-router 5.3.0. The happy-dom 20.11.15 bump is deliberately excluded: it
# breaks cookie isolation in the vitest suite (PR #25 stays open).
#
# The image moved from ghcr.io/azizahmed/jadawel_cranl to
# ghcr.io/code92-dev/jadawel_cranl when the repository transferred into the
# code92-dev organization. The package is public so CranL keeps pulling
# without registry credentials.
#
# Previously published 2026-09-03 by publish-image.yml from commit 08af13a
# (live canary release gates), tag 2.9.17-mcp-canary-gates, digest
# sha256:1c47e90074c69a58ee1e72d668b6303e053925a15cb601f3fec5fa19add31ccc.
#
# Previously published 2026-09-01 by publish-image.yml from commit ccadf39
# (responsive MCP settings modal fix), tag 2.9.16-mcp-mobile-modal, digest
# sha256:0310800c82f46c1c6a60ffef5c49122dc0843bb91e35d2c3a8be265f57852c41.
#
# 2.9.16-mcp-mobile-modal carries the responsive sidebar-modal fix on top of
# the 2.9.15 protected-field lifecycle/query-budget release and the 2.9.14
# capacity, artifact-boundary, dead-worker recovery, and Redis-outage hardening.
#
# Previously published 2026-09-01 by publish-image.yml from commit 8c49dd5
# (2.9.15-mcp-query-budget), digest
# sha256:b3564da531dd8af33566534f0a5117ae888946063ff70cbb5a156351bd050fac.
#
# Previously published 2026-09-01 by publish-image.yml from commit 3df47be
# (2.9.11-mcp-admin-summaries), digest
# sha256:8b6ddba8252f8e85956d47751374889d96321e0cfa59e91cfee6e3a3ec743421.
#
# 2.9.11-mcp-admin-summaries adds ownerless-admin protection summaries, blocks
# unsupported protected-field type conversions, hardens readiness with a bounded
# Redis canary and token headroom check, and ships the loading/conflict/read-only
# Arabic-first protection UX and responsive coverage.
#
# Previously published 2026-08-31 by publish-image.yml from release 2.9.8 @
# 0c21e63,
# digest sha256:5c03b0e117e1e2edeae6d2d8febb8bb990a9dddde225c59cd4ddf7e9ccf737b3.
#
# 2.9.8 allows the MCP policy idempotency header through cross-origin
# preflights so CranL's preview hostname can save protected-field policies to
# the canonical Jadawel API.
#
# Previously published 2026-08-24 by publish-image.yml from release 2.9.5 @
# 3f28dfc,
# digest sha256:5cb6e5ac7c0001dcf00106e00903a5d8dada5b86b2d794111afdf0ab690e4b90.
#
# 2.9.5 keeps private dashboard data-source configuration out of anonymous API
# responses while letting summary widgets render the safe aggregate result.
# This removes the public-dashboard SSR 500 without weakening share isolation.
#
# Previously published 2026-08-24 by publish-image.yml from release 2.9.4 @ 81827c1,
# digest sha256:be3bb8ec43803377a7515df5cb2e19ee5671184bb7860cb68f60b9c5064ea1c7.
#
# 2.9.4 normalizes the configured embedded-share base URL before joining the
# public dashboard route, so both base URL forms render and copy the same
# single-slash link. The focused component regression covers both forms.
#
# Previously published 2026-08-24 by publish-image.yml from release 2.9.3 @
# 779aaab, digest
# sha256:5d5c56e13f794f3cfb4d8ed118d338cdbe80c0e06c8cb26ad43768861428200b.
#
# 2.9.3 is the desktop-browser production-readiness release. It fixes malformed
# shared-dashboard API URLs and public positioning crashes, makes the default
# local template selectable again, hardens archive imports, raises backend
# keep-alive above Node's pooled-socket lifetime, and runs two bounded Nitro
# workers. Its release gate covered the full backend/frontend suites, Chrome
# and Firefox E2E, and two 600-request production-load phases with zero errors.
#
# Previously published 2026-08-22 by publish-image.yml from release 2.9.2 @
# 8f38f549d, digest
# sha256:f2a9aca605656e3361b19baedb866fd883a9fd46fa74aa3985341c02c49d7659.
#
# 2.9.2 makes the database-backed template catalog a startup invariant. It
# disables core's broad 150+ template sync, constrains any older queued task to
# the six local slugs, and reconciles synchronously after migrations. A
# successful startup therefore cannot expose the stale upstream catalog.
# User workspaces are not part of the cleanup, and later restarts are a no-op.
#
# Carried over from 2.9.0, matched Arabic and English project-management
# templates, plus Arabic and English Saudi budget-consolidation templates. It
# also enforces the Gregorian Arabic month names familiar in Saudi Arabia and
# clears Vite's generated dependency cache when correcting the datepicker locale.
#
# Previously published 2026-08-17 by publish-image.yml from tag v2.8.1 @
# c3639cd64, digest
# sha256:1047c4c1658496d8b94be17ec1eb7e00a6d5f2beff0bad4c44b8afad44bbba6e
#
# **No migration.** 2.8.1 changes one package in the image and one path lookup
# in the backup code.
#
# 2.8.1 makes backups possible at all. The image installed postgresql-client
# from POSTGRES_VERSION, the same variable that selects the *embedded* Postgres
# server, so it shipped pg_dump 15 — and this deployment backs up CranL's
# managed Postgres 16, which pg_dump refuses to touch because it will not dump
# a server newer than itself. Every backup failed on the version check.
#
# POSTGRES_CLIENT_VERSION=18 is now separate from POSTGRES_VERSION=15. Raising
# the latter would have fixed the dump and broken the image for anyone using
# the embedded database: a Postgres 16 server will not start on a data
# directory that 15 initialised. Newer is free for the client, which reads
# older servers and refuses only newer ones.
#
# Installing a newer client is not sufficient on its own. /usr/bin/pg_dump is
# Debian's pg_wrapper, which picks a major version from the default *cluster*
# — the embedded one — rather than from the server being contacted, and the
# prod stage still carries client 15 as a dependency of postgresql-15. So
# arabase.backup.runner.client_binary() reads /usr/lib/postgresql/*/bin/ and
# takes the highest major itself. pg_restore resolves the same way: a dump
# written by a newer pg_dump is unreadable by an older pg_restore.
#
# Carried over from 2.8.0, the Page view, a fourth view type beside Grid,
# Gallery and Form.
# A Page renders an HTML document written by an AI over MCP, fed with the
# view's live rows, and shares on a public link with the optional password a
# form already had. A new Page opens on a setup panel carrying the workspace's
# MCP address, the page's own number and a prompt to paste, because a page is
# authored from outside the app and an empty one is otherwise a dead end.
#
# The document is untrusted, so it never renders on the app's origin: it goes
# in an iframe sandboxed to allow-scripts *without* allow-same-origin, under a
# server-computed CSP whose connect-src is 'none'. The page is handed real
# rows, so what matters is that it cannot send them anywhere. See
# docs/PAGE_VIEW.md.
#
# Carried over from 2.7.2, the Backup admin section (Admin -> Backup): health,
# an hourly/daily/weekly schedule stored in the database rather than the
# environment, run history including failures, and a restore that will not
# write over the live database.
#
# 2.7.2 also fixed the Arabic date locale. `ar` was never imported into moment, so
# every date in the product rendered in Ukrainian — `serp` for August — because
# `uk` was the last import and moment answers a missing locale by keeping the
# one it is on. Digits stay Western, as AGENTS.md requires.
#
# Carried over from 2.7.0, the two that matter most in production:
#
#   - A public dashboard link returned every column of its backing table, not
#     just the ones its widgets display. Anyone holding a share URL could read
#     the rest of the row. Existing links keep working and are now scoped.
#   - Backup retention listed by prefix and deleted anything past the window,
#     so an empty JADAWEL_BACKUP_S3_PREFIX meant the whole bucket. The config
#     now refuses an empty prefix, which means a backup job configured that way
#     will fail loudly on this image instead of running.
#
# Also: rate limits are countable per client (they keyed on a caller-controlled
# header before, so the contact form was an open mail relay), disabled MCP tools
# can no longer be invoked by name, share tokens expire, chart and agenda
# widgets read date columns correctly, and user files are archived alongside the
# database dump.
#
# Set JADAWEL_* in the dashboard before deploying. The BASEROW_* shims still
# accept the old names, but JADAWEL_JWT_SIGNING_KEY must carry the same value
# as BASEROW_JWT_SIGNING_KEY or every issued session is invalidated.
#
# JADAWEL_ENABLE_SECURE_PROXY_SSL_HEADER=yes is worth setting here: it is what
# turns on Secure cookies and HSTS, and the all-in-one image defaults it empty.
#
# Pinned by digest, not by tag. The publish workflow pushes `:latest` alongside
# the version tag, so a tag pin does not identify a fixed image. The digest
# does, and it is the release build described above.
#
# Changing only this line has not been enough to swap the container: CranL
# reported the 2.7.2 deploy `done` while the old workers kept running, because
# a digest-only edit to a `FROM` does not invalidate its build cache. Follow
# the deploy with a reload, and verify behaviour rather than trusting `done`.
ARG JADAWEL_IMAGE=ghcr.io/code92-dev/jadawel_cranl@sha256:54994a9393c9e4e6c2c9ffb57937b0571cd18824a860f69120bae77332dbef29

# hadolint ignore=DL3006
FROM ${JADAWEL_IMAGE}

# CranL keeps deleted environment variables in the running container, so
# removing the PostHog values in its dashboard does not reliably disable
# analytics. Override both the legacy and Nuxt runtime names in Supervisor's
# global child environment so the backend, workers, and frontend all start
# with PostHog disabled.
RUN grep -Fqx 'environment =' /jadawel/supervisor/supervisor.conf \
    && sed -i 's/^environment =$/environment = POSTHOG_PROJECT_API_KEY="",POSTHOG_HOST="",NUXT_PUBLIC_POSTHOG_PROJECT_API_KEY="",NUXT_PUBLIC_POSTHOG_HOST=""/' /jadawel/supervisor/supervisor.conf

# CranL injects PORT=80 for application routing and filters attempts to persist
# a user-defined PORT value. Nitro gives PORT precedence over NITRO_PORT, so
# scope the frontend process to its internal port in Supervisor while leaving
# Caddy on :80. Fail the build if the inherited command changes instead of
# silently producing another crash-looping deployment.
RUN grep -Fqx 'command=/jadawel/supervisor/wrapper.sh YELLOW WEBFRONTEND node --import ./env-remap.mjs .output/server/index.mjs' /jadawel/supervisor/supervisor.conf \
    && sed -i '/^command=\/jadawel\/supervisor\/wrapper.sh YELLOW WEBFRONTEND node --import \.\/env-remap\.mjs \.output\/server\/index\.mjs$/a environment=PORT="3000"' /jadawel/supervisor/supervisor.conf

# The portable image defaults to one Nitro worker so it remains safe under its
# documented 768 MB frontend cap. The two-worker production benchmark removes
# single-process SSR queueing.
ENV NITRO_CLUSTER_WORKERS=2

# The base image lets every Node process grow to 4 GB, but CranL runs the whole
# app in 2 GB. Under 20 simultaneous visitors the kernel then killed processes and
# requests hung; with this limit every request was answered, twice as fast.
# See docs/DEPLOY_CRANL.md.
ENV NODE_OPTIONS=--max-old-space-size=512

# Inherited from the base image and repeated here only so the deployment target
# is readable without chasing the base: ENTRYPOINT ["/jadawel.sh"], CMD ["start"].
EXPOSE 80
