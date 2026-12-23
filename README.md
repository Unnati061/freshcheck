# Freshcheck

Freshcheck checks whether a job is still accepting applications. Paste up to 25 public job links or upload a CSV, then expand any result to see the evidence, validation method and attempt history.

[Try Freshcheck](https://freshcheck-jobs.lucenteucalyptus128.chatgpt.site/) · [Architecture](ARCHITECTURE.md) · [Evaluation report](release/RESULTS.md)

## How it works

Freshcheck checks the listing for deadlines, closure notices and application forms. Where supported, it also verifies the job ID against the employer’s hiring platform. It never submits applications.

| Status | Recommendation |
| --- | --- |
| **Active** | Keep the job in the feed. |
| **Expired** | Remove the unavailable listing. |
| **Unverified** | Lower its priority and allow revalidation. |

## Evaluation

The deployed app was tested on 30 previously unseen listings from Greenhouse, Lever and Ashby. Each platform contributed five active and five expired jobs.

| Metric | Blind test | Retest after fix |
| --- | ---: | ---: |
| Resolution rate | 96.7% (29/30) | 100% (30/30) |
| Expired precision | 100% (15/15) | 100% (15/15) |
| Expired recall | 100% (15/15) | 100% (15/15) |
| Active recall | 93.3% (14/15) | 100% (15/15) |
| End-to-end accuracy | 96.7% | 100% |
| Average response time | 1.39 s | 1.95 s |

The blind test caught every expired job. One active Ashby listing remained unverified because of trailing whitespace in its title. The retest used the same URLs after fixing that comparison.

**Coverage limits.** Five additional links from Indeed, Naukri, Instahyre, Unstop and Work at a Startup stayed unverified. Including those links, the app resolved 29/35 (82.9%) on the blind run and 30/35 (85.7%) on the retest. Access blocks and timeouts alone never establish closure.

[Evaluation method](release/METHOD.md) · [Per-URL results](release/comparison.csv) · [Metrics by source](release/metrics.json)

## Run locally

Use Python 3.11+ and Node.js 22.12+ with npm. From the project root, run these commands in a Python virtual environment.

```sh
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open [localhost:8000](http://127.0.0.1:8000/). Run `python -m pytest -q` to test the backend.

Use public links only. Local search may send listing identifiers to external providers. See [privacy settings](ARCHITECTURE.md#scope-and-privacy) to disable it.
