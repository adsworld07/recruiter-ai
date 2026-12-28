"""Shared job retry policy (G-09). Kept dependency-free so both the runtime and
the read-side stage mapping use the same number."""

# Deliveries (first run + retries) before a transiently failing job is failed.
MAX_JOB_ATTEMPTS = 8
