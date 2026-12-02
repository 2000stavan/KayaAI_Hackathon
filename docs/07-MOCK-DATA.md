# 07: Mock Data: Project Alpha

> **Owner:** C · **Deadline:** built and **frozen Wed 2 Dec night**. After freezing, only bug fixes (logged in [10-RISKS-AND-DECISIONS.md](10-RISKS-AND-DECISIONS.md)).
> **Rule:** small and coherent beats big and messy. Every cross-reference must resolve (the loader checks this).

## 1. The fictional project

| Field | Value |
|---|---|
| Name | **Project Alpha**, a 12 MW data center shell and core plus the first data hall fit-out |
| Location | Fictional ("Site A"). No real address |
| Our role | General contractor's project engineering team ("PM" = the human approver) |
| Sim start date | **Mon 2027-01-11** (Foreman's "today" at the start of every scenario) |
| Key milestones | `MS-DRYIN` (building dried in) · `MS-ENERGIZE` (permanent power energized) · `MS-HALL1-RFS` (data hall 1 ready for service) |
| Labelling | Every file header and the README say **"Synthetic data, fictional project, vendors and people"** |

## 2. Files and sizes (`data/project_alpha/`)

| File | Rows (target) | Contents |
|---|---|---|
| `project.json` | 1 | name, sim start, milestones, PM contact, working-day rules |
| `vendors.csv` | **8** | `vendor_id, name, trade, city (fictional), contact_ids, notes`, all names clearly fictional, each name followed by "(fictional)" in the display name |
| `contacts.csv` | ~14 | `contact_id, vendor_id or internal, name (synthetic), role, email (@example.com only), delegate_id?, out_of_office?` |
| `spec_index.csv` | **6–8** | `spec_ref, title, division, source_url, key_requirements` (see §3) |
| `submittals.csv` | **15** | `submittal_id, spec_ref, description, vendor_id, required_by_sim_date, submitted_sim_date?, status (not_submitted / submitted / under_review / approved / revise_resubmit), review_days, linked_po_id, linked_activity_id` |
| `pos.csv` | **6** | `po_id, vendor_id, description, amount, currency, lead_time_weeks_quoted, order_sim_date, promised_delivery_sim_date, linked_activity_id` |
| `po_lines.csv` | ~15 | `po_id, line, item, qty, unit, model_no (fictional, e.g. "KSG-480-4000-F")` |
| `activities.csv` | **25** | `activity_id, name, duration_wd, trade, is_milestone, planned_start?` |
| `activity_links.csv` | ~30 | `pred_id, succ_id, type (FS only), lag_wd` |
| `mailbox_seed.jsonl` | **~10 threads (~20 msgs)** | prior emails: transmittals, earlier promises, out-of-office replies |
| `docs/` | 3–5 small text or markdown docs | e.g. vendor quote (fictional), one datasheet summary that **references** a public datasheet by URL |
| `expected/impact_examples.json` | 3 | hand-computed CPM answers used as tests (F-10 acceptance) |

**Model numbers are fictional and patterned** (e.g. `KSG-480-4000-F`) so they can never be mistaken for real products. Real manufacturers are mentioned only inside cited reference documents, never as Project Alpha vendors.

## 3. Public sources (cite in README)

| Source | What we use | Licence and status |
|---|---|---|
| **UFGS (Unified Facilities Guide Specifications)** via WBDG (wbdg.org) | Section numbers, titles and a few requirement lines for electrical (Division 26) and mechanical (Division 23) items: switchgear or switchboards, transformers, generators, chillers, UPS | US government work, public. **Exact section numbers to be checked on wbdg.org when building `spec_index.csv`. Do not write numbers from memory.** |
| Public manufacturer datasheets (1–2) | Only as cited reference documents for realistic attributes | Linked, not redistributed |
| Typical lead-time ranges | Order-of-magnitude ranges for switchgear, transformers, generators, chillers, from public industry articles | Cite each URL in `docs/sources.md`; label as "typical public ranges" |

If a public source can't be confirmed quickly, **use a clearly synthetic value and label it synthetic**. Never present an unverified number as sourced.

## 4. Schedule design (25 activities)

A simplified data center sequence, finish-to-start links, durations in working days. Suggested backbone (C refines it):

```
A-1000 Mobilize → A-1100 Foundations → A-1200 Steel erection → A-1300 Roof & envelope → MS-DRYIN
MS-DRYIN → A-2000 Electrical rough-in → A-2140 Install 480 V switchgear → A-2160 Install transformers
        → A-2200 Utility connection → A-2300 Energize & test → MS-ENERGIZE
MS-DRYIN → A-3000 Mechanical rough-in → A-3100 Set chillers (roof) → A-3200 Piping connect
        → A-3300 Mechanical start-up
MS-ENERGIZE + A-3300 → A-4000 Data hall fit-out → A-4100 UPS install → A-4200 IST (integrated systems test)
        → MS-HALL1-RFS
```
Plus a few non-critical activities with float (fire alarm, lighting, paving) so ranking is meaningful.

**Supply-chain nodes (derived by the Impact Graph, not in activities.csv):**
for each submittal with a linked PO: `SUB review (review_days)` → `FAB-<po> (lead_time_weeks × 5 wd)` → `DEL-<po> (1 wd)` → linked install activity.

**Planted situations (must exist):**
| Situation | Purpose |
|---|---|
| Switchgear submittal `SUB-26-05` late, on the critical path, ~3 days float before the slip | Job A headline at-risk item |
| A late submittal with **plenty of float** (e.g. lighting fixtures) | Shows ranking by impact, not by days late |
| Chiller PO with promised delivery that slips 2 weeks in Job C | Job C |
| A vendor whose contact is out of office, with a delegate | S2 |
| A vendor quote whose lead time (32 weeks) conflicts with a "typical" 20 weeks | F-20 disagreement |
| A submittal that arrives **without** the required datasheet | S5 missing doc |
| ~12 of 15 submittals in various states; **~5 more than a week late** on sim start | Job A input |

## 5. Mailbox seed and scenario emails

- All addresses `@example.com`. All names synthetic.
- Vendor emails are **messy on purpose**: typos, vague dates ("early next week", "end of month"), mixed topics, a price change hidden in a paragraph, a signature with an out-of-office note.
- Each planted promise is listed in `expected/promises.json` (message ID, expected quote, expected due range) so F-09 can be scored.

## 6. Build steps (Wed)

1. Write `project.json` and the schedule backbone; compute CPM **by hand or spreadsheet** for 3 examples → `expected/impact_examples.json`.
2. Vendors and contacts (8 and ~14).
3. Spec index from UFGS (verify numbers on wbdg.org).
4. Submittals (15) and POs (6) linked to activities.
5. Seed mailbox (~10 threads).
6. Write `docs/sources.md` (every external URL plus what it was used for).
7. Run the loader's cross-reference check (A provides it Thu morning; until then, check by hand).
8. **Freeze and tag the commit** `data-v1`.

## 7. How we describe it in the README

> *Project Alpha is a fully synthetic dataset created by the team for this hackathon. Vendors, people, model numbers, prices and emails are fictional. Specification section references come from the public UFGS library (wbdg.org); typical lead-time ranges come from cited public articles (see `data/project_alpha/docs/sources.md`). No confidential or client data is used.*

## 8. As built (P2, 2 Dec)

What the dataset actually contains, where it differs from the plan above:

| Item | Plan | Built |
|---|---|---|
| Spec index | 6–8 rows | **13 rows**, all section numbers and titles **verified on wbdg.org** (UFGS list updated 19 Nov 2026). The requirement column is renamed `project_requirements_synthetic` and labelled synthetic |
| Mailbox | ~10 threads, ~20 messages | 10 threads, **16 messages**, with **10 planted promises** (5 broken or superseded by sim start, 1 with no date), 1 acceptable extra and 4 must-not-extract negatives in `expected/promises.json` |
| POs | as planned | Added `fab_after_approval_wd` (fabrication time after drawings are approved), needed when the submittal isn't approved yet |
| Milestones | no targets | `MS-ENERGIZE` target **2027-04-29** (3 days float), `MS-HALL1-RFS` target **2027-06-23** (2 days float) in `project.json` |
| Scheduling rules | described loosely in §4 | Written precisely in `project.json` (`scheduling_conventions`, `supply_chain_rules`) so P6 can reproduce the expected answers exactly |
| Lead-time sources | public articles | **None found yet**; quoted lead times are synthetic and say so (`docs/sources.md`). F-20 needs a cited typical range or a synthetic label |
| Extra doc | n/a | `docs/Q-4471.txt`, the fictional switchgear quote (32 weeks ARO, 8 weeks after approved drawings) |

**Baseline (from `expected/impact_examples.json`):** dried in 2027-01-22, energized 2027-04-26, data hall ready 2027-06-21. Late by more than 7 working days: SUB-26-05, SUB-26-07, SUB-26-09, SUB-23-02, SUB-28-01. The three worked examples are switchgear slip 3/5/7 days (energization delay 0/2/4), chiller slip 10 days (Job C: ready-for-service +1 day past target) and lighting slip 10 days (no impact, 83 days float).
