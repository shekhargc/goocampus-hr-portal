# Products & Packages

> Last full review: **2026-12-17** (previous version 2026-07-09).

## What it is for (plain English)

There are two layers:

1. **Products & Services** (`/products`): the company catalogue. Each product (e.g. "UK PGCP",
   "AMC Consulting", "AMC MCQ") has a pathway, a cost and a sale price. Finance uses it too
   (see [finance.md](finance.md)).
2. **Packages & Services** (`/admin/packages`): for each product, its **plan types** and, per
   plan:
   - the **price** (and its currency);
   - the **cost**;
   - optional **fixed sales revenue**;
   - a summary;
   - the list of **services included** (contract wording, budget, delivery stage).

These settings drive:
- the sales closed-client form (plan dropdown and package amount);
- closure revenue and the revenue report;
- foreign-currency pricing;
- the "What's included" lists that clients and ops see.

## Who uses it and the permissions

| Page | Who | Gate |
|---|---|---|
| `/products`, `/streams`, `/projects` | sales/finance admins | Sales sidebar, `sales / products`, `sales / projects` |
| `/admin/packages` | admin | Company sidebar (`company_sidebar_base.html`). The link shows for admins or holders of `company / access_master` view; the route is `@admin_required` (admin or any grant). The exact `ACCESS_ROUTE_MAP` entry is **to verify** |

## Layers

```mermaid
flowchart TD
    P[Product<br/>products_services: pathway · cost · sale_price] --> PT[Plan Types<br/>lookup_options category=plan_type<br/>linked by product_name]
    PT --> PP[plan_packages per product_id + plan_type<br/>package_amount · plan_cost · currency ·<br/>fx_markup_pct · fixed_sales_revenue · summary]
    PP --> PS[package_services<br/>what the plan includes]
    STD[plan_packages plan_type='__standard__'<br/>services every plan of the product includes] --> PS
    SC[service_catalogue<br/>master list of services] --> PS
    PP --> SALES[Sales form: plan list + package amount<br/>/sales/api/product/&lt;id&gt;, /sales/api/plan-package]
    PP --> REV[Closure revenue + Revenue Report<br/>package − cost − discount or fixed revenue]
    PP --> FX[Foreign-currency quote<br/>amc_aud_quote]
    PS --> SHOW[Client dashboard 'What's included'<br/>+ ops profile Package Deliverables]
```

## Step by step: defining a plan

1. Open `/admin/packages?product_id=<id>`. The plan types listed are the active
   `lookup_options` rows with `category='plan_type'` and `product_name` = this product's name.
   Add a new plan type with `/admin/packages/plan-type/add`.
2. For each plan, **Save** (`/admin/packages/plan/save`). Fields:
   - **package amount**: gross sale price in the plan's currency, **ex-GST**;
   - **plan cost**;
   - **currency**: INR by default; foreign currencies come from `SUPPORTED_CURRENCIES`;
   - **markup %**: foreign currencies only;
   - **fixed sales revenue**: blank = normal calculation;
   - **summary**.
3. Add services to the plan (`/admin/packages/service/add|edit|delete`): the name from the
   catalogue, the contract description word for word, a per-service budget, and a **delivery
   stage** (options = the pathway's `current_stage` list, so delivery lines up with what Ops tracks).
4. Services common to **every** plan of a product live under the hidden `__standard__` plan.

For foreign-currency plans the page shows "amount × live rate + markup% = ₹INR", plus the fixed
sales revenue.

## Tables

| Table | Role |
|---|---|
| `products_services` | the product (pathway, cost, sale price, currencies, status, project) |
| `lookup_options` (category `plan_type`) | plan types per product (`product_name`, `pathway`) |
| `plan_packages` | per (product_id, plan_type): `package_amount`, `plan_cost`, `summary`, `currency`, `fx_markup_pct`, `fixed_sales_revenue`, `is_active`, `sort_order` |
| `service_catalogue` | master list of deliverable services |
| `package_services` | services included in a plan package (description, budget, delivery stage, sort) |
| `amc_aud_pricing` | **retired** (folded into `plan_packages` by a one-time marker-gated migration). `/admin/amc-aud-pricing` now redirects here |

## Where it is used

- **Sales form**:
  - Plan Type cascades from Product through `/sales/api/product/<id>` (`sales_product_info`).
  - `/sales/api/plan-package` returns the plan's amount **and currency**. The form does not
    auto-fill a foreign amount into the ₹ field.
  - Package Value is locked for sales.
- **Closure revenue** (`_closure_revenue_cost`) and the **Revenue Report**:
  - Sales Revenue = package − plan cost;
  - Actual = − discount;
  - plans with a fixed sales revenue use that instead. See [sales.md](sales.md#revenue-numbers-two-different-things).
- **Forex**: `amc_aud_quote(plan_type, conn, product_id)` reads `plan_packages` and works for any
  non-INR currency. See [payments-refunds.md](payments-refunds.md#amc-aud-forex-one-deal-one-currency).
- **Client dashboard / ops profiles**: the "What's included" / Package Deliverables lists
  (collapsible).
- **Registration numbers** come from the product **name** keywords (`core/registration.py`), not
  from the package. An internal transfer instead uses the destination product's `pathway` column.

## Gotchas

- `plan_packages.plan_cost` is **0 until someone enters it**. Until then Sales Revenue = package.
- Plan types are matched to products by **product_name string** (not id). Renaming a product
  breaks the link to its plan types unless `lookup_options.product_name` is updated too.
- Some products carry a wrong `pathway` tag (e.g. a Consulting product tagged `plab`). Name
  matching hides this in the sales form, but anything keyed on `products_services.pathway`
  (master pathway at Ops verification, transfers) follows the tag. Check the tag when adding a product.
- `seed_pathway_product_plans()` back-fills the (pathway, product, plan types) mapping at boot.
  It is idempotent.

## Changes since July 2026 (dated)

- **2026-07-10** AMC 1 / AMC 2 AUD pricing (rate lock, fixed sales revenue ₹15,000 / ₹20,000) shown on the Packages page.
- **2026-07-14** **Currency per plan type** (any plan can be foreign-priced: currency, markup %, fixed sales revenue); the AMC-only pricing page retired.
- **2026-07-22** Sales revenue = Package − Cost − Discount for every product, taken from the plan definition.
- **2026-07-23** Package Deliverables on client profiles collapsed by default.
- **2026-07-27** Sales can no longer edit Package Value / Revenue Stream (comes from the plan).
- **2026-10-08** Plan-package API returns the currency; foreign prices no longer auto-filled as ₹.
