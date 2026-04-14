# Overnight Build Notes — 2026-04-14

## What Was Built

### Phase 1 — Contract Dashboard (`/contracts/<id>/dashboard/`)
- **Quantity Progress Panel**: Sortable HTML table showing each ContractItem with budgeted qty, completed qty (from approved WODetails), % complete, remaining qty, inline CSS progress bars, and OVERRUN alert flags for items over 100%.
- **Financial Summary Panel**: KPI cards for total contract value, total invoiced (from Invoice model), estimated cost to date (timesheets hours x labour rate), gross margin estimate, and holdback outstanding.
- **Work Order Status Strip**: Clickable status chips (Open/In Progress/Complete/On Hold) with counts. Clicking a chip Ajax-loads a WO list panel below.
- **Locate Status Widget**: Counts of Active/Expiring within 5 days/Expired locates. Red badge if expired locates have linked open WOs.
- **Crew Utilization**: CSS-only bar chart of hours per crew member this week from Timesheet model.
- All panels load via Ajax on page load from separate endpoints with skeleton loaders.

### Phase 2 — Multi-Contract Overview (`/dashboard/`)
- Operations home page showing all active contracts as cards.
- Each card shows: name, client, start/end date, % complete (weighted by contract item value), RAG status dot, uninvoiced work alert.
- RAG: Green=on track, Yellow=<10% behind schedule, Red=>10% behind or has overrun items.
- Cards sortable by: % complete, RAG status, contract value, client.
- localStorage remembers sort preference.

### Phase 3 — Daily Production Report (`/contracts/<id>/daily-report/`)
- Report for a given contract + date showing:
  - Work performed (WODetails grouped by ContractItem description)
  - Crew on site with hours
  - Active locates
  - Precon docs created that day
  - Weather field and Notes field saved to DailyLog model
- Three output formats:
  - (a) Rendered HTML page with date picker
  - (b) PDF export (falls back to HTML download since ReportLab is not installed)
  - (c) Copy to clipboard plain text for email

### Phase 4 — Alerts Engine
- Management command: `python manage.py check_alerts [--email addr]`
- Scans active contracts for: stalled WOs (3 biz days), budget items at 90%+, expiring locates (5 biz days), revenue leakage (30+ days no invoice), deadline risk (30 days out, <80% complete).
- Alert banner displayed on the Phase 2 dashboard via `/dashboard/api/alerts/`.
- Email digest capability via Django's `send_mail`.

### Phase 5 — Predictive Intelligence Layer
1. **Contract Completion Forecast**: 14-day rolling avg velocity, projected finish date, variance vs contracted end date.
2. **Labour Cost Burn Rate**: Hours x rate, projected total at completion, vs estimated_labour_cost.
3. **Warranty Risk Scoring**: WarrantyRiskScore model scoring completed concrete WOs (0-100) based on season, air content, w/cm ratio, inspector presence, cylinder breaks. Color-coded table + PDF export.
4. **Subcontractor Performance Log**: SubPerformanceLog CRUD, flag types (price_dispute/unauthorized_qty/change_order/delay), cross-contract summary at `/contracts/sub-performance-summary/`.

## Test Suite
- **34 tests, all passing** across contracts and dashboard apps.
- Coverage includes: all API endpoints, model methods, management command, CRUD operations, edge cases (overrun detection, expired locates with open WOs, RAG computation).

## TODOs for John

### TODO:JOHN items in code:
1. **`contracts/models.py` — Contract.estimated_labour_cost**: "Is there an estimated labour cost field on contracts? Using this for Phase 5 labour burn rate comparison." — I added the field but it's nullable. If you have this data somewhere else, we can point to it.
2. **`contracts/models.py` — CrewMember.hourly_rate**: "Is there a per-role labour rate? Using flat rate from settings as fallback." — Currently falls back to `LABOUR_RATE_DEFAULT = $65/hr` in settings. Set per-crew rates in admin if available.

### Things That Need Review:
- **PDF Export**: ReportLab is NOT installed. PDF downloads currently fall back to downloadable HTML. If you want true PDF, run `pip install reportlab`. I logged this rather than installing it per the constraint "no new pip packages unless nothing installed can do the job."
- **WODetail.approved**: I'm using `approved=True` on WODetail as the filter for "completed/invoiced" quantities. Verify this matches your business logic — does "approved" mean the work is accepted, or does it mean it's been invoiced? The naming suggests accepted.
- **Holdback calculation**: Currently summing `Invoice.holdback_amount` directly. If holdback is calculated as a percentage of each invoice, the model already has the field — just confirm it's being populated correctly.
- **Locate expiry filter**: The locate status widget uses `expiry_date < today` for expired. The model also has a `status` field — I'm checking both `Q(expiry_date__lt=today) | Q(status="expired")`.
- **Email settings**: The `check_alerts` management command can send email but Django's email backend is not configured. You'll need to add `EMAIL_BACKEND`, `EMAIL_HOST`, etc. to settings for production use.
- **CSRF on sub-performance delete**: The delete buttons use JavaScript to inject the CSRF token from cookies. This works when `CSRF_COOKIE_HTTPONLY = False` (the default). If you change that setting, the JS approach will need adjustment.

### Architecture Notes:
- **Database**: SQLite (dev default). For production, switch to PostgreSQL in settings.
- **Time zone**: Set to `America/Toronto` — change in settings if needed.
- **Models created**: Client, Contract, ContractItem, WorkOrder, WODetail, Invoice, Locate, CrewMember, Timesheet, PreconDoc, DailyLog, WarrantyRiskScore, SubPerformanceLog.
- **No new pip packages installed** (Django was not installed, had to install it as the framework itself).
- **All Ajax returns JSON, vanilla JS only** — no jQuery, no React, no chart libraries.

### Missing/Not Installed Packages:
- **ReportLab**: Needed for true PDF generation. Currently falls back to HTML. `pip install reportlab` to enable.
- **WeasyPrint**: Alternative PDF library, also not installed. ReportLab is simpler.
- **Celery**: Referenced in task but not installed/needed. The management command can be run via cron. Email uses Django's built-in `send_mail`.
