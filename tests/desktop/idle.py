"""Judge an idle measurement; this module does not start a display server."""


def assess(clock, rss, buckets):
    return {"status": "not_measured"}
