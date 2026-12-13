# 07 — UI style guide

Every page in the site looks and behaves the same way. This file is the contract for templates, the way docs 01–06 are for data and logic. It applies to every page, for every role, whoever writes it. Owner: AUTH-04.

## Rules (read these first)

1. **One stylesheet, no framework.** Pages use `backend/static/css/care.css`, derived from the agreed mockup, and the tiny shared script `backend/static/js/care.js`. Do not load Bootstrap, Tailwind or any other CSS framework or icon font. Their class names (`.btn`, `.card`, `.table`) collide with ours. One exception: the two analytics pages draw their charts with Chart.js (05 T1 "optional Chart.js for analytics"), served from `backend/static/js/vendor/chart.umd.min.js` (no CDN): the finance analytics page (`/staff/finance/analytics/`), driven by `backend/static/js/finance_analytics.js`, and the admin Business analytics page (`/staff/admin/analytics/`), driven by `backend/static/js/business_analytics.js`; the chart colors are set in those scripts. No other page loads it.
2. **No page-level CSS.** No `<style>` blocks and no `style="..."` attributes in templates. If a page needs a new reusable style, add it to the matching section of `care.css` using the tokens below, and add it to this guide in the same PR.
3. **Style with classes, not tags or long selectors.** Don't add rules like `a { ... }`, `.card span { ... }` or `aside { ... }` that silently restyle components placed inside them (this is how the header's Sign in button once became white on white). Scope rules to a class, and check new pages at phone width (about 390px) as well as desktop.
4. **Extend a layout, never `base.html`.** Public pages extend `layouts/public.html`, customer pages `layouts/customer.html`, employee pages `layouts/staff.html`.
5. **Every view carries a guard** from `accounts/guards.py`. The layout only changes appearance; the guard is the access control (table below).
6. **Menus come from `backend/core/navigation.py`.** Never write a sidebar in a page. To add your page, name its URL to match the entry there (or edit the entry). Employees never get public, Explore or customer links.
7. **Server-rendered forms.** POST, then redirect, then GET. `{% csrf_token %}` in every form. Show errors next to fields with the shared partial.
8. **Escape everything.** Django autoescaping stays on. Never use `|safe` or `mark_safe` on data from the database or the user.
9. **The mockup is the flow reference.** Match its screens and wording where the spec agrees; where the mockup and docs 01–06 disagree, the docs win.

## Layouts and guards

| Page kind | Template extends | View guard (`accounts/guards.py`) | Who gets in |
|---|---|---|---|
| Public website (home, cruises, catalogs) | `layouts/public.html` | `@public_page` | Guests and customers. Employees are redirected to their own dashboard. |
| Sign in, register | `layouts/public.html` | `@guest_only` | Guests. Signed-in users go to their home. |
| Customer pages (dashboard, travelers, reservations) | `layouts/customer.html` | `@customer_required` | Active customers |
| Booking and payment steps | `layouts/customer.html` | `@verified_customer_required` | Customers with a verified email |
| Employee pages | `layouts/staff.html` | `@staff_required(OPERATIONS_MANAGER, ADMINISTRATOR)` or `@staff_permission_required("publish_trip")` | Listed groups, or groups holding that permission (`accounts/roles.py`) |

Class-based views use `CustomerRequiredMixin`, `VerifiedCustomerRequiredMixin` or `StaffRequiredMixin` (set `staff_groups` or `staff_permission`). JSON endpoints use the DRF permission classes `IsCustomer`, `IsVerifiedCustomer`, `IsStaffMember`, `HasStaffPermission`.

Outcomes: a guest is redirected to the login page with `?next=` (JSON: 401); a signed-in user in the wrong portal gets 403; a record that isn't theirs gets 404 from the view's owner-filtered query:

```python
row = fetch_one(
    "SELECT ... FROM GSC_TRIP_GROUP WHERE TRIP_ID = %s AND GROUP_NO = %s AND BOOKED_BY_USER_ID = %s",
    [trip_id, group_no, request.user.id],
)
if row is None:
    raise Http404
```

Where users land after login or when clicking the logo is `home_url_for(user)`: the customer dashboard, or the staff member's own dashboard.

## Page skeleton

```django
{% extends "layouts/customer.html" %}
{% block title %}My travelers{% endblock %}
{% block content %}
<div class="heading">
  <div>
    <h1>My travelers</h1>
    <p class="muted">Profiles you can add to a reservation.</p>
  </div>
  <div class="actions"><a class="btn" href="{% url 'bookings:traveler-add' %}">Add traveler</a></div>
</div>

<div class="card">
  ...
</div>
{% endblock %}
```

- `title` is the browser tab text; " · CARE" is appended automatically.
- Every page starts with a `.heading` row: one `h1`, an optional one-line `p.muted` subtitle, and the page's main actions on the right.
- Django `messages` (success, warning, error) appear at the top automatically. Use them after a POST redirect: `messages.success(request, "Traveler saved.")`.

## Tokens

Use the CSS variables, never raw hex values, in any new rule.

| Token | Value | Use |
|---|---|---|
| `--navy` | `#132e43` | Header bar, selected sub-tab, code blocks |
| `--teal` | `#087e84` | Primary buttons, links, active nav, current wizard step |
| `--ink` | `#183041` | Body text |
| `--muted` | `#627585` | Secondary text, subtitles, table headers |
| `--line` | `#dce5eb` | Borders, dividers |
| `--bg` | `#f4f7fa` | Page background |
| `--surface` | `#f6f9fb` | Tiles, table header row |
| `--red` | `#ac3337` | Destructive actions, errors |
| `--green` | `#147455` | Success |

- **Font:** system UI stack at 15px, line height 1.55 (`--font`). Monospace only for SQL in `.code`.
- **Type scale:** `h1` 30px (one per page), `h2` 21px (card or section titles), `h3` 17px, `.small` 13px, `.metric` 29px for dashboard numbers.
- **Corners:** 6px on buttons and inputs (`--radius`), 10px on cards (`--radius-card`).
- **Layout widths:** sidebar 230px; content up to 1400px. Below 800px the sidebar becomes a horizontal strip and two-column grids stack.

## Components

### Containers

| Class | Use |
|---|---|
| `.card` | White panel for each block of content. Put an `h2` at the top when it needs a title. |
| `.grid` | Responsive grid of cards or tiles (min 220px each). `.grid.two` for exactly two columns. |
| `.split` | Main column plus a narrower side column (e.g. wizard step plus running bill). |
| `.tile` | Small gray box inside a card, e.g. a dashboard figure. As an `<a class="tile">` it becomes a quick-link box. |
| `.section` | Adds space above a heading that starts a new part of the page. |
| `.hero` | Home page banner only. |
| `.empty` | Centered muted message when a list has no rows, with the next action as a button. |
| `.narrow` | Caps the content width for single-form pages (sign in, register, password reset). |

### Buttons

| Class | Use |
|---|---|
| `.btn` | The primary action. At most one per form or card. |
| `.btn.alt` | Secondary actions (Back, Cancel, Edit). |
| `.btn.danger` | Destructive actions (Cancel reservation, Delete traveler). Always followed by a confirmation step. |
| `.btn.sm` | Compact buttons inside table rows. |
| `.linkbtn` | A button that should look like a link. |
| `.actions` | Wrapper for a row of buttons. |

Button labels are verbs: "Save traveler", "Confirm reservation", "Publish cruise", not "OK" or "Submit". Any form that creates something (booking, payment, publish) gets `data-submit-once` so its button disables after the first click (`static/js/care.js`); the server still rejects duplicates. A button with `data-confirm="Cancel this reservation?"` asks before submitting, in the site's own confirmation box (`#confirm-dialog` in `base.html`; its main button repeats the action's label and is red for `.danger` buttons). **Never use the browser's `confirm()`, `alert()`, `prompt()` or `window.open()`**: browsers can block them for a site, and they look like they come from the browser rather than CARE. Messages after an action use Django messages (`.notice`). `core/test_ui_rules.py` fails the build on these calls, on inline styles or handlers, and on multi-line `{# #}` comments.

### Status tags

Use `.tag` with one modifier, always the same mapping:

| Status | Class |
|---|---|
| Payment FULLY PAID, trip OPEN, reservation RESERVED with zero balance, "Cleared" | `.tag.good` |
| Payment PARTIAL, trip CLOSED, "Free fare" (under 5) | `.tag.warn` |
| Payment UNPAID or INVALID, trip or reservation CANCELLED | `.tag.bad` |
| Trip DRAFT or COMPLETED, anything neutral | `.tag` |

Show the status word itself in the tag (e.g. `<span class="tag warn">Partial</span>`), not a color alone.

### Messages and notices

`.notice` for inline information, `.notice.good` for success, `.notice.warn` for caution (e.g. "Prices are frozen once published"), `.notice.bad` for errors. Django messages map automatically (`MESSAGE_TAGS` in settings).

### Forms

```django
<form method="post" novalidate>
  {% csrf_token %}
  {% include "partials/form_errors.html" %}
  <div class="fields">
    {% include "partials/field.html" with field=form.first_name %}
    {% include "partials/field.html" with field=form.last_name %}
  </div>
  <div class="formfoot">
    <a class="btn alt" href="{% url 'bookings:travelers' %}">Cancel</a>
    <button class="btn" type="submit">Save traveler</button>
  </div>
</form>
```

- Labels on every input; required fields get a red `*` (`.req`) automatically from the partial. Forms with optional fields add the line "Fields marked * are required." at the top.
- Validate on the server in the Django form; browser validation is a convenience only.
- After an error, re-render with the user's selections kept.
- `.fields.stack` puts one field per row (narrow forms such as sign in).
- Lists of checkboxes (travelers, packages) use `.checkrow` rows.

### Tables

- Wrap in `<div class="tablewrap">` so wide tables scroll on phones.
- Headers in plain words ("Balance", not "OUTSTANDING_BALANCE"); the CSS uppercases them.
- Money and counts right-aligned with `class="num"` on `th` and `td`.
- Every list page has an empty state, a stable sort and `.pagination` when it can exceed 25 rows.
- Sub-tab filters (Upcoming / Past / Canceled) use `.subtabs` with links; the selected one gets `.sel`.
- A grid of inputs in a table (the draft fare matrix and the standard rate matrix, both rendered by `operations/_fare_matrix.html`) uses `table.matrix`: each cell input keeps a readable minimum width and the table scrolls on phones instead of squeezing them.

### Domain pieces

| Class | Use |
|---|---|
| `.steps` / `.step` / `.step.current` / `.step.done` | Booking wizard progress (5 steps, numbers in `<b>`). |
| `.sumline` / `.sumline.total` | Itemized bill lines; the last line is the total. |
| `.timeline` / `.stop` | Cruise itinerary, one `.stop` per port. |
| `.tripcard` / `.triphead` | Cruise cards in search results and on the home page. |
| `img.photo` / `.photo.wide` / `.photo.thumb` / `.photo.preview` | Uploaded cruise and room type photos, always cropped to a fixed shape: full card width (16:9) on cards, `.wide` banner on the cruise page, `.thumb` in a table, `.preview` on the staff photo card. Address `{{ MEDIA_URL }}{{ row.IMAGE_PATH }}`; omit the `<img>` when there is no photo. Decorative on cards (`alt=""`, the name is next to it); elsewhere `alt` names the cruise or room type. |
| `.metric` | Large number on dashboards. |
| `.barrow` / `.bar` | Simple horizontal bar charts in analytics: `<div class="barrow"><label>March</label><progress class="bar" max="100" value="37">37%</progress><strong>$1,200.00</strong></div>`. The bar length comes from the `value` attribute (0–100, computed in the view), never from an inline style. |
| `.cardhead` / `.chartbox` / `.chartbox.large` / `dialog.chartdialog` | Chart.js charts on the two analytics pages only (rule 1): card title (`h3`) with an Expand button or a short note, the fixed-height box the canvas fills, and the wide dialog that shows the expanded chart. |
| `.code` | Preformatted text on staff pages, such as the audit log's old and new values. |
| `dialog.confirm` | The one site-wide confirmation box in `base.html`, opened by `data-confirm`; pages never add their own. A plain confirmation page is also fine. |
| `<dialog>` with `.modalhead` | Larger in-page panels (not confirmations). |

## Text and data formatting

| Data | Format | Template |
|---|---|---|
| Money | `$1,610.00`, always two decimals | `${{ amount|floatformat:"2g" }}` |
| Date | `Mar 4, 2027` | `{{ value|date:"M j, Y" }}` |
| Date and time | `Mar 4, 2027, 4:00 PM UTC` | `{{ value|date:"M j, Y, g:i A" }} UTC` |
| Reservation reference | `CARE-0101-0003` (trip, group number) | build in the view from both key parts |
| Ages | "34 at sailing" | age at first departure (docs/01 B5) |
| Itinerary dates | Label which one: Boarding, Sails, Docks, Disembark by | docs/03 F2 |

- Stored times are UTC; always label them "UTC".
- Never show a money amount calculated in the browser as authoritative; the server computes every bill.
- Headings and buttons use sentence case ("My reservations", "Make payment").
- Error messages say what to do next ("Room 804 was just booked. Choose another room."), never raw database errors.

## Accessibility

- One `h1` per page; headings in order.
- Every input has a `<label>`; never rely on placeholder text alone.
- Links for navigation, `<button>` for actions. Everything works with the keyboard; the stylesheet provides a visible focus outline.
- Status is never color-only: tags contain their word.
- Tables use `<th>` for headers.

## Not allowed

- Loading Bootstrap or any other CSS/JS framework (except Chart.js on the two analytics pages, rule 1), or a CDN font or icon set.
- `<style>` blocks, inline `style=""`, or new color values outside the tokens.
- Sidebars or menus built inside page templates.
- Public, Explore or customer links on any employee page; booking buttons for employees.
- Hiding a button as the only protection for an action.
- The mockup's role switcher, "LOCAL MOCKUP" banner or localStorage data on real pages.
