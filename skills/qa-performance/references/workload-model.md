# Workload model

A workload says who sends what, how often, for how long, and what counts as holding up. Write it as JSON under `.qa/work/performance/<name>.json` with the Write tool, then turn it into a script with `k6_script.py` (`references/tools.md`). The workload holds paths, never an address: the run gives the base URL.

## The fields

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | Lower-case letters, digits and hyphens; also the script's name |
| `model` | yes | `closed`, `open` or `stress` (below) |
| `vus` | yes | Virtual users: the closed model's users, the most the open model may use, or the users a stress run starts from |
| `peak_vus` | stress only | The users a stress run climbs to, above `vus` and within the grant's `max_vus` |
| `duration_s` | yes | Seconds of load. The grant's `max_duration_s` must be at least `duration_s + 5` |
| `think_time_s` | closed and stress | Seconds each user waits after a response, above 0 |
| `rate_per_s` | open only | Requests started each second, whatever the responses do |
| `request_timeout_s` | no | Seconds before a request counts as failed; default 10 |
| `requests` | yes | One to twenty entries: `name`, `method`, `path` (starting with one `/`), `headers` (no `Host`), `expect` (the status that counts as a success), `weight` (how often, relative to the others; default 1), `body` (a string or a JSON value; none for GET) |
| `thresholds` | yes | The objectives: `{metric: [expression, …]}`. Each becomes `{threshold, abortOnFail: true, delayAbortEval: '5s'}` |

## Closed, open or stress

- **Closed** (`constant-vus`): `vus` users each send a request, wait for the answer, wait `think_time_s`, and go again. The load follows the service: when it slows down, fewer requests are sent. Use it for "N users at once", which is what most requests mean by users. The most requests a second it can send is `vus / think_time_s`; that must not pass the grant's `max_rps`.
- **Open** (`constant-arrival-rate`): `rate_per_s` requests start every second, from up to `vus` users, whatever the answers do. The load does not ease when the service slows down, so queues show. Use it for "R requests a second", an arrival rate from production traffic, or when the closed model would hide a slowdown. `rate_per_s` must not pass `max_rps`; when every user is busy, k6 drops iterations (`dropped_iterations`), which is itself a result.

- **Stress** (`ramping-vus`): closed users that hold `vus` for a third of `duration_s`, climb to `peak_vus` in the next third and stay there for the rest (30 seconds at least). Set `vus` to the load objective's users and `peak_vus` to the most the grant allows, or that the user asked for. Every limit is checked against the peak: `peak_vus` within `max_vus`, and `peak_vus / think_time_s` within `max_rps`.

A load run says whether the objectives hold at the load they name. A stress run goes past that load. When it passed, the figures of the whole run stayed within the objectives while the users climbed to the peak; that does not show that they hold at the peak, because the calm part counts too and can hide slow or failed requests at the end. To say that an objective holds at the peak, make a `closed` run at the peak's users. When an objective is crossed, `vus` (max) in the table says how many users were active when the run stopped, not `vus_max`, which is the peak k6 set up at the start; a crossing shows late, for the same reason, so that number is an upper indication of where the trouble began. Never quote one of its percentiles as the figure at the peak. It stops at the first crossed objective, so it says nothing about recovery.

Users in a request ("20 users") are VUs of a closed model unless the user speaks of a rate. If they give neither think time nor rate, propose one (an assumption, `asm add`) and say which you used.

## Objectives as thresholds

| Objective | Threshold |
|---|---|
| 95% of requests under 200 ms | `"http_req_duration": ["p(95)<200"]` |
| one endpoint's p99 under 500 ms | `"http_req_duration{name:list orders}": ["p(99)<500"]` (the request's `name`) |
| fewer than 1% failed requests | `"http_req_failed": ["rate<0.01"]` |
| at least 50 requests a second served | `"http_reqs": ["rate>=50"]` |
| every response the expected status | `"checks": ["rate==1"]` |

Durations are milliseconds; `http_req_failed` counts responses outside 200–399 and transport errors. Thresholds are the run's tests: the run is `failed` when one is crossed. An objective the user did not state is never a threshold of yours without an open assumption that proposes it.

## Choosing the numbers

- Users, rate and duration come from the user's objective or their grant. The grant's limits are the ceiling, never a target.
- A run shorter than about 30 seconds measures start-up more than the steady state. Two runs, one after the other, show the noise; a difference smaller than the gap between them is not a difference.
- The data volume changes the result (a listing over 10 orders and over 10,000 are different tests). Start the service with the volume the objective is about, through its own options (for example `--preload N`), and say which volume you used.
- A run on this machine against a local copy is `simulated` for any question about the real deployment (`references/labels.md`).

## A worked workload

A workload for a small invoicing service, in the shape `k6_script.py` takes (5 users for 30 seconds, `--max-vus 5 --max-duration-s 60 --max-rps 100`), with the service started with the data-volume option its objective names (here 300 invoices):

```qa-workload invoice-listing
{
  "name": "invoice-listing",
  "model": "closed",
  "vus": 5,
  "duration_s": 30,
  "think_time_s": 0.2,
  "requests": [
    {"name": "list invoices", "method": "GET", "path": "/invoices", "headers": {"Authorization": "Bearer example-token"}, "expect": 200, "weight": 1}
  ],
  "thresholds": {
    "http_req_duration": ["p(95)<200"],
    "http_req_failed": ["rate<0.01"]
  }
}
```
