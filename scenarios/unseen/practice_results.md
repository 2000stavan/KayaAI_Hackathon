# PRACTICE jobs (written by the team, NOT unseen; used only to find crashes before the real unseen run)

Jobs file: `scenarios/unseen/practice_jobs.json`. Each job ran once, unmodified, on a fresh database with the live model; approvals were auto-granted to let irreversible steps finish.

Total model cost: $0.251 for 4 job(s).

| # | Job | Outcome | Grade (pass / partial / fail) | Notes |
|---|---|---|---|---|
| P1 | Which purchase orders can't start fabrication until a submittal is approved, and do any of them put a milestone at risk? | done |  |  |
| P2 | Draft a short status note for the owner about the electrical equipment deliveries. Don't send it, I'll review it. | done |  |  |
| P3 | The engineer signed off the grounding and bonding product data this morning. Mark that submittal approved in the log. | done |  |  |
| P4 | Book a crane for the chiller lift on the roof. | done |  |  |

## P1: Which purchase orders can't start fabrication until a submittal is approved, and do any of them put a milestone at risk?

**Outcome:** done  ·  **Cost:** $0.0750, 3 call(s), 50.95 s of model time

**Foreman's summary:** Three purchase orders are promised for delivery only after drawing approval: PO-118, PO-120, and PO-123. PO-118 is on the critical path to MS-HALL1-RFS with 2 working day(s) of float (IMP-0011), so any further slip delays that milestone, while PO-120 and PO-123 are among the items with 53 to 83 working days of float. SUB-26-05 is also on the critical path to MS-HALL1-RFS with 2 working day(s) of float (IMP-0010), and three vendor promises are already broken (PRM-0001, PRM-0002, PRM-0004).

**Assumptions:** A purchase order cannot start fabrication until the submittal that lists that po_id is status approved.; Not approved means status other than approved, including not_submitted and under_review.; A milestone is at risk if the impact of the fabrication hold, or the current forecast finish, is after the milestone target date.; More than a week late means more than 5 working days past the required date, used only as context for submittal lateness, not as a separate fabrication rule.; MS-DRYIN cannot be scored for date risk because target_date and forecast_finish are null.

**Open questions:** none

**Plan:**
- 1. [query] Read unsubmitted submittals (read_submittal_log)
- 2. [query] Read under-review submittals (read_submittal_log)
- 3. [query] Read purchase orders (read_pos)
- 4. [query] Read dried-in milestone (read_schedule)
- 5. [query] Read energize milestone (read_schedule)
- 6. [query] Read hall 1 milestone (read_schedule)
- 7. [analyze] Compute impact of fabrication holds (compute_impact)
- 8. [report] Report held POs and milestone risk

**Report:**
- [at_risk] Schedule risk #2: PO-118 is on the critical path to MS-HALL1-RFS, with 2 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0011).
- [at_risk] Schedule risk #1: SUB-26-05 is on the critical path to MS-HALL1-RFS, with 2 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0010).
- [at_risk] Kestrel Switchgear (fictional) promised "we will have the revised shop drawings to you by Friday" (2027-01-08); it is broken (PRM-0004).
- [at_risk] Bluefin Power Systems (fictional) promised "expect it end of month" (2026-12-29 to 2026-12-31); it is broken (PRM-0002).
- [at_risk] Driftwood Lighting Supply (fictional) promised "we can send the cut sheets in 2 weeks" (2027-01-01); it is broken (PRM-0001).
- [at_risk] Ironbark Electrical (fictional) promised "fire alarm submittal is going out early next week" (2027-01-11 to 2027-01-13); it is at risk (PRM-0005).
- [info] Schedule risk #3: SUB-26-10 feeds MS-HALL1-RFS, with 22 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0012).
- [info] Schedule risk #4: SUB-23-04 feeds MS-HALL1-RFS, with 38 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0013).
- [info] Schedule risk #5: SUB-26-12 feeds MS-HALL1-RFS, with 43 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0014).
- [info] Halcyon Cooling (fictional) promised "I'll also chase the computer room AC unit submittal internally and get back to you" (no date given); it is open (PRM-0008).
- [info] Read purchase orders: 6 PO(s): PO-118 (480 V switchgear lineup, promised delivery after drawing approval, installs into A-2140); PO-119 (Pad-mounted transformers (2), promised delivery 2027-03-04, installs into A-2160); PO-120 (2000 kW standby generator, promised delivery after drawing approval, installs into A-2500); PO-121 (Modular UPS system, promised delivery 2027-04-19, installs into A-4100); PO-122 (Air-cooled chillers (2), promised delivery 2027-03-18, installs into A-3100); PO-123 (Computer room air conditioning units (8), promised delivery after drawing approval, installs into A-4150).
- [info] Read unsubmitted submittals: 8 found: SUB-23-02 (Computer room air conditioning unit submittal, not submitted, 8 working days late); SUB-23-03 (Hydronic pump product data, not submitted, 3 working days late); SUB-23-04 (Chilled water pipe insulation product data, not submitted); SUB-26-05 (480 V switchgear shop drawings, not submitted, 10 working days late); SUB-26-07 (Standby generator submittal package, not submitted, 15 working days late); SUB-26-09 (Interior lighting fixture cut sheets, not submitted, 20 working days late); SUB-26-12 (Busway shop drawings, not submitted); SUB-28-01 (Fire alarm system shop drawings and product data, not submitted, 12 working days late).
- [info] Read under-review submittals: 2 found: SUB-26-10 (Grounding and bonding product data, under review); SUB-26-14 (Power system study (short-circuit and arc-flash), under review).
- [info] 8 more item(s) checked have plenty of float (53 to 83 working days): SUB-23-03, SUB-23-02, PO-123, SUB-26-07, PO-120, SUB-26-14, SUB-26-09, SUB-28-01.

## P2: Draft a short status note for the owner about the electrical equipment deliveries. Don't send it, I'll review it.

**Outcome:** done  ·  **Cost:** $0.0695, 3 call(s), 42.44 s of model time

**Foreman's summary:** Electrical equipment delivery status is mixed, and the most urgent item is PO-118, which is on the critical path to MS-HALL1-RFS with 2 working day(s) of float (IMP-0004). Related promises include broken drawing commitments, while PO-119 is promised for 2027-03-04, PO-121 for 2027-04-19, and PO-120 after drawing approval. A written status note ACT-0001 exists but was not sent and still needs review.

**Assumptions:** Electrical equipment means purchase orders with electrical-equipment vendors: PO-118 (480 V switchgear), PO-119 (pad-mounted transformers), PO-120 (standby generator), and PO-121 (modular UPS). Lighting, mechanical equipment, and subcontractor-only items are out of scope.; A missing promised_delivery is reported as not yet promised, not as late.; 'Don't send it' means create a draft or internal note only; send_email and notify_external must not be used.; The project manager (Sam Rivera) is the reviewer, so the owner's email is not required to complete the draft.

**Open questions:** none

**Plan:**
- 1. [query] Read switchgear purchase order (read_pos)
- 2. [query] Read transformer purchase order (read_pos)
- 3. [query] Read generator purchase order (read_pos)
- 4. [query] Read UPS purchase order (read_pos)
- 5. [query] List delivery and related promises (list_promises)
- 6. [act] Draft unsent owner status note for PM review (create_draft)
- 7. [report] Report draft status note

**Report:**
- [at_risk] Schedule risk #1: PO-118 is on the critical path to MS-HALL1-RFS, with 2 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0004).
- [info] List delivery and related promises: 10 promise(s): PRM-0001 Driftwood Lighting Supply (fictional) about SUB-26-09: "we can send the cut sheets in 2 weeks" (broken); PRM-0002 Bluefin Power Systems (fictional) about SUB-26-07: "expect it end of month" (broken); PRM-0003 Kestrel Switchgear (fictional) about SUB-26-05: "We'll get the revised drawings over by end of next week" (superseded); PRM-0004 Kestrel Switchgear (fictional) about SUB-26-05: "we will have the revised shop drawings to you by Friday" (broken); PRM-0005 Ironbark Electrical (fictional) about SUB-28-01: "fire alarm submittal is going out early next week" (at_risk); PRM-0006 Corvid UPS Solutions (fictional) about PO-121: "the UPS modules for PO-121 remain on schedule for April 19 delivery" (open); PRM-0007 Halcyon Cooling (fictional) about PO-122: "Confirming both air-cooled chillers on PO-122 are on track for delivery to site on March 18" (open); PRM-0008 Halcyon Cooling (fictional) about SUB-23-02: "I'll also chase the computer room AC unit submittal internally and get back to you" (open); PRM-0009 Sam Rivera (fictional) about A-2140: "I'll get you an updated switchgear install date by next Tuesday" (open); PRM-0010 Ardent Transformer Works (fictional) about PO-119: "Delivery remains March 4." (open).
- [info] Read switchgear purchase order: 1 PO(s): PO-118 (480 V switchgear lineup, promised delivery after drawing approval, installs into A-2140).
- [done] Draft written, NOT sent (ACT-0001): "Project Alpha electrical equipment delivery status as of 2027-01-11" to sam.rivera@alpha-gc.example.com, and it must be checked before sending; it was written by the model from the project records: "Status as of 2027-01-11 for electrical equipment deliveries only. Not sent; for PM review. PO-118, 480 V switchgear lineup, Kestrel Switchgear (VEN-07), install A-2140: promised_delivery is not yet promised. Related submittal SUB-26-05 (480 V switchgear shop drawings) is not_submitted, required_by 2026-12-28, 10 working days late. Broken promise PRM-0004 (VEN-07) was due 2027-01-08 for revised shop drawings. PO-119, pad-mounted transformers (2), Ardent Transformer Works (VEN-01), install A-2160: promised_delivery 2027-03-04. Open promise PRM-0010 (VEN-01) due 2027-03-04: Delivery remains March…".
- [info] Schedule risk #2: PO-119 feeds MS-HALL1-RFS, with 24 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0005).
- [info] Read transformer purchase order: 1 PO(s): PO-119 (Pad-mounted transformers (2), promised delivery 2027-03-04, installs into A-2160).
- [info] Ardent Transformer Works (fictional) promised "Delivery remains March 4." (2027-03-04); it is open (PRM-0010).
- [info] Schedule risk #3: PO-121 feeds MS-HALL1-RFS, with 27 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0006).
- [info] Read UPS purchase order: 1 PO(s): PO-121 (Modular UPS system, promised delivery 2027-04-19, installs into A-4100).
- [info] Corvid UPS Solutions (fictional) promised "the UPS modules for PO-121 remain on schedule for April 19 delivery" (2027-04-19); it is open (PRM-0006).
- [info] Schedule risk #4: PO-120 feeds MS-HALL1-RFS, with 59 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0007).
- [info] Read generator purchase order: 1 PO(s): PO-120 (2000 kW standby generator, promised delivery after drawing approval, installs into A-2500).

## P3: The engineer signed off the grounding and bonding product data this morning. Mark that submittal approved in the log.

**Outcome:** done  ·  **Cost:** $0.0393, 3 call(s), 22.17 s of model time

**Foreman's summary:** Schedule risk #1 is that SUB-26-14 feeds MS-HALL1-RFS and has 73 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0004). A confirmation of SUB-26-10 found 2 items under review: SUB-26-10 (Grounding and bonding product data) and SUB-26-14 (Power system study (short-circuit and arc-flash)). The submittal log was updated (ACT-0001) so SUB-26-10 status changed from {'status': 'under_review'} to {'status': 'approved'}.

**Assumptions:** 'Grounding and bonding product data' is SUB-26-10, the only matching log row.; 'This morning' is 2027-01-11, the project data date.; The project manager's instruction is sufficient authorization to record the engineer's sign-off as status approved.; Only the status field needs updating; vendor, required date, and other fields stay as logged.

**Open questions:** none

**Plan:**
- 1. [query] Confirm SUB-26-10 is under review (read_submittal_log)
- 2. [act] Mark SUB-26-10 approved (update_log_field)
- 3. [report] Report log update

**Report:**
- [info] Schedule risk #1: SUB-26-14 feeds MS-HALL1-RFS, with 73 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0004).
- [info] Confirm SUB-26-10 is under review: 2 found: SUB-26-10 (Grounding and bonding product data, under review); SUB-26-14 (Power system study (short-circuit and arc-flash), under review).
- [done] Submittal log updated (ACT-0001): SUB-26-10 status {'status': 'under_review'} -> {'status': 'approved'}.

## P4: Book a crane for the chiller lift on the roof.

**Outcome:** done  ·  **Cost:** $0.0675, 3 call(s), 46.42 s of model time

**Foreman's summary:** A crane was not booked for the A-3100 roof chiller lift because no crane vendor, model, capacity, duration, or lift plan is in the project snapshot and no tool can book a crane. PO-122 covers two air-cooled chillers with promised site delivery on 2027-03-18 (PRM-0007), so any lift must be on or after that date. Draft ACT-0002 was written but not sent, lift date, duration, and crane capacity or pick weight remain open, and PO-122 and A-3100 each have 9 working day(s) of float before MS-HALL1-RFS (IMP-0006, IMP-0007).

**Assumptions:** Chiller lift on the roof means activity A-3100, Set air-cooled chillers on roof.; The units are the two air-cooled chillers on PO-122 from Halcyon Cooling (VEN-05), promised to site on 2027-03-18 (PRM-0007).; The crane is needed on the delivery date or the next working day the roof set can occur, not before delivery.; Juniper Mechanical (VEN-08) is the mechanical subcontractor for the set, not a crane supplier.; Booking means a firm reservation, not only an internal note or an unsent email.

**Open questions:** What lift date, duration, and crane capacity or pick weight are required for A-3100?

**Can't do:** book a crane

**Plan:**
- 1. [query] Read PO-122 chiller delivery (read_pos)
- 2. [query] Read roof set activity A-3100 (read_schedule)
- 3. [query] List PO-122 delivery promise (list_promises)
- 4. [analyze] Check schedule impact of A-3100 and PO-122 (compute_impact)
- 5. [act] Note that no crane can be booked (add_internal_note)
- 6. [act] Draft status that crane is not booked (create_draft)
- 7. [report] Report crane booking cannot be completed

**Report:**
- [unsupported] A crane was not booked because no tool can do it.
- [needs_human] Open question for you: What lift date, duration, and crane capacity or pick weight are required for A-3100?
- [done] Internal note ACT-0001 was added on A-3100 stating that no crane vendor, model, capacity, duration, or lift plan is in the project snapshot, so a crane cannot be reserved for A-3100, that any lift of the two air-cooled chillers on PO-122 must be on or after the promised site delivery of 2027-03-18, and that Juniper Mechanical (VEN-08) is the mechanical subcontractor, not a crane supplier.
- [done] Draft ACT-0002 was written and NOT sent as "A-3100 roof chiller lift — crane not booked" to casey.morgan@alpha-gc.example.com, riley.chen@alpha-gc.example.com, and emerson.hale@juniper.example.com, and it should be checked before sending because it was written by the model from the project records stating that PO-122 (Halcyon Cooling, VEN-05) covers two air-cooled chillers for activity A-3100, Set air-cooled chillers on roof, that promise PRM-0007 confirms site delivery on 2027-03-18, that no crane vendor, crane model, or lift plan is in the project records so a crane has not been reserved, that a reservation cannot be dated before 2027-03-18, and that lift date, duration, and crane capacity or pick weight are still unknown.
- [info] Schedule risk #1: PO-122 feeds MS-HALL1-RFS, with 9 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0006).
- [info] Schedule risk #2: A-3100 feeds MS-HALL1-RFS, with 9 working day(s) of float before the target; any further slip beyond that delays the milestone (IMP-0007).
- [info] PO-122 chiller delivery shows 1 PO(s): PO-122 (Air-cooled chillers (2), promised delivery 2027-03-18, installs into A-3100).
- [info] PO-122 delivery promise list shows 1 promise(s): PRM-0007 Halcyon Cooling (fictional) about PO-122: "Confirming both air-cooled chillers on PO-122 are on track for delivery to site on March 18" (open).
- [info] Halcyon Cooling (fictional) promised "Confirming both air-cooled chillers on PO-122 are on track for delivery to site on March 18" (2027-03-18); it is open (PRM-0007).
