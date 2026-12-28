# Panel idle evidence

`python3 -I tests/desktop/idle.py TRACE` judges one run from an external sampler. It exits 0 for within budget, 1 for over budget, and 2 when the trace cannot support a measurement. The unit-test fixtures are synthetic controls, not measured panel results.

Keep the launcher and controls closed. Warm the panel for at least 30 seconds, then start on a clock-minute boundary. Sample the same panel process externally once a second for ten minutes; use RSS in KiB. Record the pinned executable, backend, host, output geometry, scale, and clock setting with the trace. Measure clock on and clock off separately. An instrumentation or accounting failure invalidates the run; do not fill a lost sample with zero or the previous sample.

The JSON object has three required fields:

- `clock`: boolean, whether the clock is visible and running.
- `rss`: the 600 `[second, kib]` pairs, seconds 0 through 599 without gaps or duplicates.
- `buckets`: ten objects, indexed by `minute` from 0 through 9. `timer` and `other` count self-caused wait returns, `protocol` counts protocol-only returns such as heartbeats, and `external` counts returns due to outside change or input. Assign each wait return once; a return with self-caused work must not be hidden in `protocol`. Any `external` return makes the run unfit to judge. `clock_commits` counts commits that change only the clock; `other_commits` counts the remaining commits.

The bar's RSS high-water sample must be at most 16 MiB. For each minute separately, a clock-on run permits at most two self-caused wake-ups and one clock-only commit; clock-off permits none. No other commits are expected in either state. The report gives the RSS range and the self-caused and protocol counts separately. This judge does not prove that the clock shows the correct time or that its recorded damage really was confined to the clock; separate functional and compositor rows must show those facts. It does not start a compositor or collect the trace itself.
