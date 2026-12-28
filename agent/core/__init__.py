"""Core investigation entry points."""


def reinvestigate(bundle_path, trace, extra_reads):
    from agent.core.reinvestigation import reinvestigate as run

    return run(bundle_path, trace, extra_reads)
