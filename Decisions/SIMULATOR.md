# Decisions: the incident simulator

The simulator, its workload and its injectors. What is true now is in
[SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md), [DB_THROTTLING_INJECTOR.md](../Docs/DB_THROTTLING_INJECTOR.md)
and [CASCADE.md](../Docs/CASCADE.md).

## 2026-10-12 · Faults reach a handler through a DynamoDB table, as time windows

**Decided:** A fault that a Lambda applies to itself (a slowdown, a failing payment) is an item in the
`anomalypulse-fault-config` table with a start and an end. Each handler reads its own items through the telemetry
layer. Not Lambda environment variables, not SSM Parameter Store, and not on/off switches.
**Why:** Changing an environment variable recycles every warm execution environment, so each incident would begin and
end with a cold-start burst that normal runs never have, a fingerprint the model could learn instead of the incident
(`cold_start` is a feature). Parameter Store reads default to 40 per second for the account, which a traffic spike
across many environments could reach. A time window starts everywhere at the same instant, ends exactly, and a crashed
simulator can't leave it on.
**Where:** M3-1 (#11), PR #63; PR #68 removed Payment's last environment-variable switches;
[SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md), "Control-plane injectors".

## 2026-10-12 · Telemetry tied to a run by time, so one run at a time

**Decided:** Requests carry no experiment id. A run's telemetry is everything in its time range, and a lock in the
experiments table allows one run at a time.
**Why:** The experiment id maps one-to-one to the label, so putting it in telemetry would leak the answer.
**Where:** M3-1 (#11), PR #63; [SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md).

## 2026-10-12 · What was asked stays apart from what was measured; nothing persistent changes

**Decided:** A manifest records `params` (resolved from the seed) apart from `observed` (measured). No injector changes
persistent infrastructure such as table capacity or a Lambda's configuration.
**Why:** A measured throttle rate stored with the inputs would make two runs of the same seed record different
configurations. With nothing persistent changed, there is nothing to tear down after any run, and nothing to restore
after a crash.
**Where:** M3-1 (#11), PR #63; [SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md), "Teardown and cost".

## 2026-10-15 · An open-loop workload at 20 rps, and a run that falls behind fails

**Decided:** The workload sends Poisson arrivals at a fixed rate whether or not earlier requests have answered: 20 rps
in the plan's 60/15/10/10/5 mix by default. A run whose steps come more than 10 s late fails as `FellBehind`.
**Why:** Open-loop traffic keeps offering a slow service the same load, as real users would; a closed loop would back
off and soften the incident. A sleeping laptop stops the simulator's timers: one validation run slept through its
recovery, finished 25 minutes late with its traffic stopped, and still said `COMPLETED`.
**Later:** Every dataset batch, and from 2026-11-07 every live run, moved to the runner host
([DATASET.md](DATASET.md)).
**Where:** M3-2 (#12), PR #66; [SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md).

## 2026-10-15 · Every payment in a dependency-failure window fails

**Decided:** The payment-failure injector has one parameter, `timeout_ms`. Each payment call in the window waits that
long, then answers 503, and Order records a slow 502 with `dependency_error`. Above Order's 6 s read timeout (the
stress slice) it becomes a real timeout.
**Why:** `timeout_ms` is the only dependency-failure axis the plan's bands define. A failure rate would be a second
parameter with no train and test bands, to be added, with bands, only if the classifier found dependency failures too
easy. None was added.
**Where:** M3-4 (#14), PRs #65 and #68; [SIMULATOR_INTERFACE.md](../Docs/SIMULATOR_INTERFACE.md).

## 2026-10-15 · A new Products table, created provisioned at 200 RCU / 5 WCU

**Decided:** `anomalypulse-products-v2`, created `PROVISIONED`, replaced the original Products table.
**Why:** `GET /products`, 60% of traffic, is a full-table scan, and a scan's cost depends on the table's history, not
its data. On throwaway copies of the same 25 products, a scan cost 0.5 RCU on a table created provisioned, 2.0 on one
created on-demand, and 4.0 on one switched from on-demand to provisioned, as the old table had been: a 10× spike
consumed all of the 500 RCU it then had. At 200 RCU a 10× spike uses 38% of capacity, and the injector can still drive
5.5× (1,100 reads/s).
**Where:** M3-3 (#13), PR #70; [DB_THROTTLING_INJECTOR.md](../Docs/DB_THROTTLING_INJECTOR.md).

## 2026-10-15 · The throttling window opens with a surge that spends the burst bank

**Decided:** The injector reads at 10× capacity until DynamoDB's burst bank is spent, then holds the band's ratio. The
window counts as throttling from 5 s after the bank was seen spent (`label_from`).
**Why:** DynamoDB banks up to 300 s of unused capacity, so at ratio *r* throttling starts only after 300/(*r* − 1)
seconds. Without a surge, M3-3's validation saw no throttling at all at 1.75× and the first throttle 174 s in at 3.0×:
the lower training band would barely throttle in a 5-minute window. Excluding the onset keeps the surge itself out of
the labeled windows.
**Where:** M3-3 (#13), PR #70; [DB_THROTTLING_INJECTOR.md](../Docs/DB_THROTTLING_INJECTOR.md), "Burst capacity, and
when the incident starts".

## 2026-10-15 · Retry amplification only beside a stage that fails requests

**Decided:** A cascade that uses retry amplification overlaps it with a stage that fails requests: payment failure in
training cascades, and DB throttling at 5.5× or above only in test and stress cascades.
**Why:** Retries answer failures. In M3-5's validation, 2.1× throttling and a 380 ms slowdown failed 19 of 50,490
requests, and the retry stage resent one.
**Where:** M3-5 (#15), PR #64; [CASCADE.md](../Docs/CASCADE.md), "It needs failures to amplify".

## 2026-10-16 · Sixteen clients, and the surge ends on 10 s of served reads

**Decided:** The throttling injector's reads take turns over 16 boto3 clients. The surge ends when the reads DynamoDB
served over the last 10 s average no more than 1.5× capacity. The batch rejects a run in which DynamoDB served more
than 1.25× capacity over any minute after `label_from`, or whose steady throttle rate is more than 0.1 below
`1 − 1/offered_ratio`.
**Why:** From the runner host the surge ended on a read refused about 3 s into a full bank, and the window ran on burst
capacity: at 2.0× the table served the whole load for the whole window, and Product's p95 didn't move. One client
inside the region sent every call over one to three connections, and over those DynamoDB spent burst at about
950 RCU/s, in a seesaw of served and refused seconds. From a laptop, or over 16 clients from the runner, it served
2,000 RCU/s until the bank ran out at 33 s. Two rules judged over one second were tried and reverted: both fired 3–9 s
in, on a full bank.
**Where:** M4-1 (#16), PR #72 (commit `1f013f1`); [DB_THROTTLING_INJECTOR.md](../Docs/DB_THROTTLING_INJECTOR.md).
