# Release protocol and evidence

23 December 2026 UTC. Two disjoint sets of 30 public job URLs. Each set has five open and five unavailable URLs per provider. We repeated the same five restricted probes alongside each set. The labels were assembled from direct publisher responses independently of Freshcheck and frozen before each run. The reviewer was the coding assistant. There was no independent human panel or application submission.

## Sampling

- The first set (labels.json) uses published Palantir, Notion and Cloudflare jobs. The second set (blind.json) uses Veeva, Ramp and Discord. Published postings were selected by position in the publisher feeds. Lever and Ashby must expose a corresponding application URL. Greenhouse must have an individual job record with application questions.
- Expired candidates came from the public [2025 internship archive](https://github.com/Bearcat56/Summer2025-Internships) and [SimplifyJobs listings](https://github.com/SimplifyJobs/Summer2027-Internships). We removed tracking parameters and terminal application suffixes to check the posting itself. An old date or archive flag alone was insufficient. Each set uses 15 distinct expired employer paths. No prior benchmark IDs were reused in the 30 supported cases.
- Lever returned a direct 404 with removal text. Ashby returned 404 at both posting and application URLs. Greenhouse redirected the job to the employer board with error=true, its individual public API returned 404 and the ID was absent from a populated official board feed. An unavailable URL does not prove an employer has stopped recruiting for every similar opening.
- These are evidence-based labels, not a random market sample. The archive and public feed criteria select clearly observable cases. The engine and reviewer share upstream publisher data. The second set tests new jobs and employers within similar page patterns. It cannot measure accuracy for new templates, every source, or fraudulent listings.
- The restricted set deliberately reuses the Visa Unstop posting with a prior explicit closure and passed deadline, plus four previously attempted links with unknown truth. Naukri is an application action, Indeed India and Work at a Startup are permission gated, and Instahyre denied the local request. No credentials, challenge solving, proxy rotation or application submissions were used.

## Execution

run.py sends one URL per ordinary POST /api/validate with refresh=true. Each endpoint receives the same list. It checks the echoed URL and rejects cached or simulated rows. No label is sent to either service. The first pass used public v5 and the previous local backend. The retest used v6 and the repaired local backend. Only the second set's first pass on v6 is blind to the initial repairs. A whitespace fix informed by that pass is verified separately on v7. The raw results remain separate. Source policies, network timeouts and changing availability can alter a repeat run.

- labels.json SHA-256 at freeze: 5e2d8552efa746cb8d967ded1b3b33d313f2016213aa14e236c450e93ba3561d
- blind.json SHA-256 at freeze: 8e6d76ca7d350d26783a0fc02998e24e439e682d064519205f27add4f6c47867
- Hashes refer to the original Windows working copies. Git line-ending conversion can change byte hashes.
- live-check.json is an extra cache control using an unseen Cloudflare job. Its public ATS metadata was compared with two forced runs around a normal cache read. The matching title, returned ID, timing, cache flag and changed timestamps support genuine validation. They cannot rule out upstream HTTP caches.
- local-profile.json records local HTTP request timings for six cases in a separate run. It excludes DNS, client setup, HTML parsing and other application work from each individual request time. Client timing in comparison.csv covers the whole API round trip. Each row is a separate call, with pacing outside the timed interval. Hosted timings include the Worker's waits for crawl delays. Prior batched timings are not directly comparable.

## Metrics

Resolution is (Active + Expired) / all requests. Expired precision is correct Expired / predicted Expired. Class recall divides correctly identified examples by all labels of that class, including abstentions. Resolved accuracy scores only conclusive decisions with known labels. End-to-end accuracy counts abstentions as misses on known labels. Confirmed yield divides verified correct decisions by *all* attempts, including unknown labels. Undefined denominators are null. Unknown cases count in coverage. They cannot establish recall or verified correctness. All-URL results include the restricted probes. Never pool repeated calls across versions as independent examples.

Recompute offline with python release/score.py. To collect a new run with permissions in place, run python release/run.py public blind-trial1 or substitute local. Use a unique run name. Names beginning with blind use the second set. Other names use the first. The official scoring script reads only named release runs. Refresh manual labels before reporting later performance.
