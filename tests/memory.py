"""Whether a program loses memory while it works, from many readings of its size. A single reading may be off by megabytes: the
system gives and takes pages when it likes. A loss goes on for as long as the work does, so the middle of the later readings is
higher than the middle of the earlier ones."""
import ctypes
import struct
import subprocess
import sys


def size(pid):
    """What a process holds, in KiB: on macOS its footprint, which is what the system charges it for, elsewhere its resident size.
    On macOS the resident size also counts pages that the process has given back and the system has not taken yet, and it wanders
    by megabytes."""
    if sys.platform != "darwin":
        said = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout
        return int(said)
    # struct rusage_info_v0 of <sys/resource.h>: 16 bytes, seven numbers of 8, and then the footprint.
    use = ctypes.create_string_buffer(512)
    if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(pid, 0, use) != 0:
        raise OSError(f"the size of process {pid} cannot be read")
    return struct.unpack_from("Q", use.raw, 72)[0] // 1024


def grown(sizes):
    """How far the middle of the later half is over the middle of the earlier half: what was lost in half of the work between the
    first reading and the last."""
    assert len(sizes) >= 16 and len(sizes) % 2 == 0, sizes
    half = len(sizes) // 2
    early, late = (sorted(part) for part in (sizes[:half], sizes[half:]))
    middle = lambda part: (part[(half - 1) // 2] + part[half // 2]) / 2
    return middle(late) - middle(early)
