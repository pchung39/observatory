"""Discovery: find a repo's model calls without running anything (SPEC §3, M6.1–M6.2).

`discover(root)` reads source only, never imports or executes it, sends nothing and writes
nothing. It returns an inventory of workloads, each one a model call traced to the function the
app calls, with every fact marked observed, inferred or unknown. `profile(root, entry)` follows
one workload upstream and downstream.
"""

from observatory.discovery.harness import profile
from observatory.discovery.scan import discover

__all__ = ["discover", "profile"]
