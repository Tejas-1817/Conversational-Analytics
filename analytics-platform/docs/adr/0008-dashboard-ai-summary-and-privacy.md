# ADR 0008: Dashboard AI Overview Summary & Strict Creator-Only Privacy

## Status
Accepted

## Context
The Dashboards feature previously supported `published` visibility (allowing tenant users and admins to read other users' dashboards) and a manually edited `overview_summary`. Adding an LLM-powered **Summarize** action requires strict data-governance guarantees so no unauthorized table data, PII, or cross-user dashboard content ever leaks into prompts, caches, or responses.

## Decisions

### 1. Creator-Only Dashboard Privacy (Breaking Change)
- Every dashboard, tab, widget, saved insight, cached result, overview summary, and AI summary generation endpoint is accessible **only to the user who created it**.
- All non-creators (including same-tenant users, `ADMIN`, `VIEWER`, and other-tenant users) receive `404 Not Found` (never `403`, which would confirm existence).
- Migration `021_dashboard_ai_summary_and_privacy.sql` converts existing `published` dashboards to `private` and sets `visibility` default to `'private'`. API create/update routes reject `visibility='published'`.

### 2. What Data Leaves the Database for the LLM
- Full query result tables are **never** sent to the LLM.
- `app/services/dashboard_summary.py` (`build_dashboard_facts`) calls the shared `execute_insight_for_user` helper (enforcing source access, table-level RBAC, 10,000-row cap, per-user permission-fingerprinted cache, and `mask_result_rows`).
- Locked or errored widgets are skipped (recording only title and `"no access"` / error reason).
- Any column containing `<masked: sensitive column>` is **excluded completely** from the facts document.
- Only compact deterministic statistics (min/max/mean, non-additive-safe sums, top-5/bottom-3 categories, time-series deltas/peaks/lows) and truncated user notes (inside `<<<UNTRUSTED_DASHBOARD_FACTS>>>` delimiters) are sent, capped at `dashboard_summary_max_widgets` (12) and `dashboard_summary_max_facts_chars` (12,000).
- `LLMProvider.generate_text` is used (over `AIOrchestrator`) because the summary is free-form safe Markdown rather than a Pydantic JSON schema, and `LLMProvider` already handles Gemini/Ollama timeouts and fallback models.

### 3. Grounding Verification & Fallback
- `check_summary_grounding` extracts `[W#]` citations, ISO dates, and numbers (with thousands-separator, `K`/`M`/`B`, and rounding tolerance) and checks every item against the facts.
- If unsupported items are found, generation retries **once** with the offending items listed. If still unsupported, the summary is returned with `warnings` and is never auto-saved.
- If the LLM provider fails or times out, a deterministic `build_fallback_summary` is returned (`fallback: true`).

### 4. Preview vs. Save & Audit
- `POST /dashboards/{dash_id}/summary/generate` returns a preview without persisting anything, cached per `(tenant_id, user_id, dash_id, inputs_hash, permission_hash)` for `dashboard_summary_cache_ttl_seconds` (300s), rate-limited per user (`10/hour`), and guarded by a per-user/dashboard in-flight lock.
- Saving reuses `PATCH /dashboards/{dash_id}` with `overview_source` (`manual`, `ai`, `ai_edited`), `overview_generated_at`, `overview_inputs_hash`, and `overview_model`.
- Tenant admins can disable the feature via `tenant_policies.allow_dashboard_ai_summary` (`403` when disabled).
- Audit logs record only metadata (`widget_count`, `skipped_count`, `provider`, `has_warnings`, `fallback`) — never prompts, rows, or summary text.
