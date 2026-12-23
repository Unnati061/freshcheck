# Release review | 23 December 2026

**Use direct ATS links where possible.** Keep Unverified visible. The earlier field study measured zero expired recall when Unstop blocked its seven expired examples. That failure still matters. The new balanced test answers a different question about three directly accessible publishers. It does not establish that Unstop works reliably.

## Supported postings

Each set contains 15 active and 15 expired jobs, five of each per provider. Set A exposed the initial issues. Set B was sourced after repairs, with new IDs and new active employers. The independent release estimate is the first pass on set B. All later measurements on the same URLs are retests. No results were relabeled.

| Set and engine | Resolution | Expired precision | Expired recall | Active recall | Resolved accuracy | End-to-end | Mean client time |
|---|---:|---:|---:|---:|---:|---:|---:|
| A public v5 | 60.0% | 4/4 | 4/15 | 14/15 | 18/18 | 18/30 | 1.86 s |
| A local before | 83.3% | 10/10 | 10/15 | 15/15 | 25/25 | 25/30 | 2.10 s |
| A public v6 retest | 96.7% | 14/14 | 14/15 | 15/15 | 29/29 | 29/30 | 1.91 s |
| A local retest | 96.7% | 15/15 | 15/15 | 14/15 | 29/29 | 29/30 | 2.97 s |
| **B public v6 blind** | **96.7%** | **15/15** | **15/15** | **14/15** | **29/29** | **29/30** | **1.39 s** |
| B local blind | 100% | 15/15 | 15/15 | 15/15 | 30/30 | 30/30 | 2.87 s |
| B public v7 retest | 100% | 15/15 | 15/15 | 15/15 | 30/30 | 30/30 | 1.95 s |

Set B public results by source were 10/10 Greenhouse, 10/10 Lever and 9/10 Ashby. No active posting was removed. The initial public Ashby comparison rejected one title with trailing whitespace. A sample of 15 expired postings is too small for a broad precision guarantee.

## Restricted sources and overall performance

All five restricted probes remained Unverified on both blind runs. Only the previously confirmed expired Visa listing on Unstop had a usable label. Its missed closure makes restricted expired recall 0/1. With no decisions, precision and accuracy among resolved listings are undefined. Four cases have no independent labels. Do not assign them a conveniently correct status.

| Set B with five probes | Resolution | Expired precision | Expired recall | Active recall | Accuracy on resolved | End-to-end on known labels | Correct / all requests |
|---|---:|---:|---:|---:|---:|---:|---:|
| Public v6 | 29/35 | 15/15 | 15/16 | 14/15 | 29/29 | 29/31 | 29/35 |
| Local | 30/35 | 15/15 | 15/16 | 15/15 | 30/30 | 30/31 | 30/35 |
| Public v7 retest | 30/35 | 15/15 | 15/16 | 15/15 | 30/30 | 30/31 | 30/35 |

The hosted Worker refuses unapproved domains before fetching. Locally, the policy request to Unstop returned 403. Indeed and Work at a Startup did not authorize the relevant path or host. Naukri supplied a state-changing application link that the validator never requested. Instahyre denied the GET. The employer directory and public search did not establish the same requisition. No browser or model can reliably classify absent content.

## Reproducible faults

- On set A, the old Worker tested the Ashby application route alone. The repaired Worker checks the original posting too and requires a consistent missing-page response. It retains ambiguity on conflicts.
- The prior Greenhouse path treated the error redirect as an ordinary board redirect. Both paths now require the exact publisher error destination, an individual API 404 and an absent ID on a complete, populated board. A failed redirect or missing API record alone is insufficient.
- The Worker gives a timed-out Lever API read one paced retry. The original public set A had two Lever timeouts. One direct-page timeout still prevented an expired decision on retest. An active Lever job timed out on the local retest. Limits and access controls are respected.
- On set B, v6 compared a trimmed structured title against a raw Ashby title. Version 7 compares full trimmed titles before shortening display text. The identity check still requires matching board and job ID.

## Live behavior and latency

An extra public Cloudflare posting returned the same job ID, title and application path as the publisher API. The first refresh took 605 ms from the client. A normal cache read took 88 ms and preserved the check timestamp. The next forced refresh took 575 ms with a new timestamp. The source separates demo fixtures from POST /api/validate. No case IDs are used by validation code. This supports live validation, without claiming every intermediary cache was cold.

Blind set B mean server times by source, measured in milliseconds:

| Source | Worker | Local |
| --- | ---: | ---: |
| Greenhouse | 766 | 3,166 |
| Ashby | 737 | 2,073 |
| Lever | 2,284 | 3,355 |
| All 30 | 1,262 | 2,864 |

The client added about 125 ms to the Worker mean and 5 ms locally. The discrepancy is mainly inside validation. Local HTTP uses DNS checks, pinned connections and a new HTTP client on each retrieval. The six-case profile recorded five HTTP requests for a missing Greenhouse posting including policy files, and three for an active Ashby posting. Production can read a public API or application route directly. Lever's crawl delay increases Worker time. An available sample of 28 Worker validation events had median CPU time 4 ms and median wall time 769 ms. That log sample was incomplete and is not paired one-to-one with test requests. Geography, connection reuse and upstream caching were not isolated experimentally. Fast policy refusals also reduce averages on mixed workloads.

See [raw comparisons](comparison.csv), [metrics by platform](metrics.json), [method and sampling limits](METHOD.md), [live control](live-check.json) and [local profile](local-profile.json).
