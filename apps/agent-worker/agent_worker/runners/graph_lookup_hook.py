"""PreToolUse hook for claude-code: the code index with the grep or the read
(graph_shape `terse-hooks`; the why and the rules are in
`agent_worker.graphmcp.lookup_hooks`).

Run by the runner's interpreter as `python -I <this file> <state>`, from the
`--settings` file `claude_code.write_headless_settings` writes, only on a step
whose graph is staged or served in the `terse-hooks` shape. `<state>` is a
file beside that settings file, outside the checkout; the step's graph
delivery is beside it. `-I` drops PYTHONPATH and the script's directory, so
the package is the installed worker's, as the `swarm-lookup` launcher's is.

FAIL OPEN. A package it cannot import, input it cannot read, an answer
slower than the limit: exit 0, nothing written, and the call runs unchanged.
It never writes `updatedInput` or a permission decision.
"""

import os
import sys


def main() -> int:
    try:
        from agent_worker.graphmcp import lookup_hooks
    except ImportError:
        # Fail open: the call runs unchanged.
        return 0
    return lookup_hooks.main(sys.argv[1:])


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    # Not `sys.exit`: an answer past the time limit is still running in a
    # daemon thread, and the call must not wait for it.
    os._exit(code)
