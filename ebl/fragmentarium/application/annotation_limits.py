"""Linux resource ceilings local to a single image or inference subprocess."""


def limit_resources(memory_mib: int, cpu_seconds: int, file_bytes: int = 0) -> None:
    import resource

    for kind, bound in (
        (resource.RLIMIT_AS, memory_mib * 1024 * 1024),
        (resource.RLIMIT_CPU, cpu_seconds),
        (resource.RLIMIT_FSIZE, file_bytes),
        (resource.RLIMIT_CORE, 0),
    ):
        _, hard = resource.getrlimit(kind)
        limit = bound if hard == resource.RLIM_INFINITY else min(bound, hard)
        resource.setrlimit(kind, (limit, limit))
