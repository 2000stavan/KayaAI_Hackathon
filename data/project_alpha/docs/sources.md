# Project Alpha: data sources

**Project Alpha is a fully synthetic dataset** created by the team for the Kaya AI Hackathon. The project, site, vendors, people, emails, prices, quote and model numbers are all fictional. No confidential or client data is used.

## Public sources used

| Source | What we used | How it was checked |
|---|---|---|
| **UFGS (Unified Facilities Guide Specifications) public library, WBDG**: https://www.wbdg.org/dod/ufgs | Section numbers and official titles only, for the 13 rows in `spec_index.csv` (Divisions 23, 26 and 28) | Read from the WBDG UFGS document list (UFGS Master updated 19 Nov 2026) in a browser on 2 Dec 2026. Each row records `verified_on`. |

The `project_requirements_synthetic` column in `spec_index.csv` is **our own synthetic summary**, not text quoted from UFGS.

## Synthetic (not from any source)

| Data | Notes |
|---|---|
| Vendors, contacts, emails | All names end in "(fictional)"; all addresses use `example.com` |
| Prices, quoted lead times, fabrication durations | Plausible values chosen by the team. **Not sourced.** Do not present them as market data |
| Model numbers | Patterned codes (e.g. `KSG-480-4000-M`) that are not real products |
| Schedule | Simplified data center sequence; remaining durations from the data date 2027-01-11 |

## Specialist reference data (synthetic)

No public source was cited for "typical" lead times, so the mock specialists' reference files in
`data/project_alpha/specialists/` (`lead_time_reference.md`, `spec_checks.md`) are **synthetic and say so** in their
first line. They exist to show the conductor checking a specialist's answer; they are not market data.
