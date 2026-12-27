"""Whether a program loses memory while it works, from many readings of its size. A single reading may be off by megabytes: the
system gives and takes pages when it likes. A loss goes on for as long as the work does, so the middle of the later readings is
higher than the middle of the earlier ones."""
import subprocess


def size(pid):
    """Resident memory of a process, in KiB."""
    said = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout
    return int(said)


def grown(sizes):
    """How far the middle of the later half is over the middle of the earlier half: what was lost in half of the work between the
    first reading and the last."""
    assert len(sizes) >= 16 and len(sizes) % 2 == 0, sizes
    half = len(sizes) // 2
    early, late = (sorted(part) for part in (sizes[:half], sizes[half:]))
    middle = lambda part: (part[(half - 1) // 2] + part[half // 2]) / 2
    return middle(late) - middle(early)
