<!-- The owner's brief for the News build, 09-Dec-2026 (reports/kaamchaluhai-news/prompts-draft.md, section 1). Kept as the record of what was asked; not read by code. -->

Build the News section for Kaam Chalu Hai as ONE PR in the existing worktree `infra-tracker-news` (branch `feat/news`). Rebase it on master first; master is now `a99af0b`. Your story detector (`news_detect.py`, uncommitted) stays.

The owner rejected short "fact items" as too basic. Every article must tell the **whole story of the project**, the way a good trade reporter would. Example, Vadodara–Mumbai Expressway Package VIII:
- first awarded to Roadway Solutions India Infra in 2021, on Hybrid Annuity;
- terminated in March 2023, then re-awarded to the same company on EPC in November 2023;
- both sides served notices in December 2025;
- the Delhi High Court stayed the termination on 2 January 2026 and lifted the stay on 13 January;
- an arbitral award of over ₹1,019 crore went to the Supreme Court;
- in a re-tender the lowest bidder, Bansal Construction, refused the award;
- the fourth tender went to Ashoka Buildcon: ₹1,465 crore, 18 months, letter of acceptance on 20 November 2026;
- context: Packages 9 and 10 are also stuck, leaving an 87 km gap.

Build:
1. **Research step** (prompt 2): a `claude -p` call with only WebSearch and WebFetch. It collects the project's history from official pages, Parliament answers, court reports, company filings and news, each fact with its link and date.
2. **Writer** (prompt 3) and **checker** (prompt 4), both `claude -p` with no tools and JSON out. A draft that fails the check goes back to the writer once, then is dropped and logged.
3. **Pictures, made by code:**
   - a map from our own geometry, colouring the story's package against its neighbours;
   - for projects not built or not mapped yet, an **estimated map**: look up the end points named in tender titles on OpenStreetMap Nominatim (at most 1 request a second, generic user agent, results cached in the DB), draw straight or indicative lines over the existing network, and label it plainly "Approximate route from the tender's stretch names, not the official alignment";
   - a timeline graphic from the dated events;
   - a chart when the story compares packages or bids.

   No third-party photos.
4. **Drafts and approval:** keep the drafts table, `tracker news list|approve|reject`, and a daily digest. Nothing is published without the owner's approval.
5. **Site:**
   - `/news/` list and `/news/<slug>/` pages: headline, dek, picture, body with subheads, key-facts box, timeline, sources;
   - links to the project pages, and the project page links back to its stories;
   - RSS, sitemap and Open Graph image.

   Seven languages come later. English first.

**First milestone, before finishing the pipeline:** write 5 real draft articles from this week's events through the pipeline. Render them as a local HTML preview with their pictures and send the owner the path and screenshots. Use the Package VIII story and Ahmedabad Metro Phase 3 (seven viaduct packages, bids closed 3–5 December; it needs the estimated map). The owner reviews these before you continue.

**Data bugs found while sampling.** Fix them in the same PR, or list them:
- The "Re-tendered on 10-Oct-2026" event on Package VIII came from the **Authority Engineer consultancy** tender ("CS for AE"), not the works tender. Consultancy and AE tenders must not count as a re-tender of the works.
- Package 9 (Karvad–Jujuwa) still shows "being built". The Lok Sabha answer of 30-Jul-2026 (AU2062) says it was terminated.
- Namma Metro Green and Purple lines, and Surat Metro Lines 1 and 2, each carry one identical phase-level cost change. Never use these as story facts.

**Rules:**
- Commits by Araval Technologies, with no Claude trailer. Don't merge.
- No paid APIs.
- No private persons' names.
- Screenshots of every new screen go to the owner before merge.
