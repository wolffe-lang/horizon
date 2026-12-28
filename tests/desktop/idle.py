"""Judge ten minutes of panel idle evidence without starting a display server."""

import argparse
import json


MINUTES = 10
SAMPLES = MINUTES * 60
MAX_RSS_KIB = 16 * 1024
COUNTERS = ("timer", "other", "protocol", "external", "clock_commits", "other_commits")


def missing(why):
    return {"status": "not_measured", "reason": why}


def assess(clock, rss, buckets):
    """Validate a quiet, complete trace before judging memory and each minute's budget."""
    if type(clock) is not bool:
        return missing("clock flag is not a boolean")
    if not isinstance(rss, list) or len(rss) != SAMPLES:
        return missing("expected 600 one-second resident memory samples")
    if not isinstance(buckets, list) or len(buckets) != MINUTES:
        return missing("expected ten minute buckets")
    for second, sample in enumerate(rss):
        if (not isinstance(sample, list) or len(sample) != 2
                or type(sample[0]) is not int or sample[0] != second
                or type(sample[1]) is not int or sample[1] <= 0):
            return missing(f"missing or invalid RSS at second {second}")
    for minute, row in enumerate(buckets):
        if (not isinstance(row, dict) or type(row.get("minute")) is not int or row["minute"] != minute
                or any(type(row.get(key)) is not int or row[key] < 0 for key in COUNTERS)):
            return missing(f"missing or invalid counters at minute {minute}")
    if any(row["external"] for row in buckets):
        return missing("external changes disturbed the idle interval")

    memory = [value for _, value in rss]
    wake_limit = 2 if clock else 0
    self_wakes = [row["timer"] + row["other"] for row in buckets]
    protocol_wakes = [row["protocol"] for row in buckets]
    clock_commits = [row["clock_commits"] for row in buckets]
    other_commits = [row["other_commits"] for row in buckets]
    reasons = []
    if min(memory) > MAX_RSS_KIB:
        reasons.append(f"RSS exceeded {MAX_RSS_KIB} KiB")
    for minute, row in enumerate(buckets):
        if self_wakes[minute] > wake_limit:
            reasons.append(f"minute {minute}: more than {wake_limit} self-caused wake-ups")
        if row["clock_commits"] > int(clock) or row["other_commits"]:
            reasons.append(f"minute {minute}: unexpected panel commits")
    return {
        "status": "fail" if reasons else "pass",
        "reasons": reasons,
        "rss_kib": {"min": min(memory), "max": max(memory)},
        "self_wakes": self_wakes,
        "protocol_wakes": protocol_wakes,
        "clock_commits": clock_commits,
        "other_commits": other_commits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", help="JSON file containing clock, rss and buckets")
    args = parser.parse_args()
    try:
        with open(args.trace, encoding="utf-8") as source:
            data = json.load(source)
    except (OSError, UnicodeError, ValueError) as e:
        report = missing(str(e))
    else:
        if isinstance(data, dict):
            report = assess(data.get("clock"), data.get("rss"), data.get("buckets"))
        else:
            report = missing("expected a trace object")
    print(json.dumps(report, sort_keys=True))
    return {"pass": 0, "fail": 1, "not_measured": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
