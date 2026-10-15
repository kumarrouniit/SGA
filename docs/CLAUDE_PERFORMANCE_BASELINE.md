# Claude migration performance baseline

## Offline mocked benchmark

`scripts/benchmark_claude.py` drives the FastAPI `/api/v1/seo/analyze` path
in-process with a deterministic fake Claude client. It performs three warm-up
calls and then 25 measured calls for one fixed synthetic evidence payload.
The fake client performs no HTTP request, does not initialize the Anthropic
SDK, and incurs no provider charge. Latency includes TestClient/FastAPI,
LangGraph routing, Pydantic validation, and fake response handling. It is not
Claude model latency or an end-to-end provider benchmark.

Run it with:

```sh
uv run --locked --no-sync python scripts/benchmark_claude.py
```

Output includes Python/platform/machine details, logical CPU count, system
memory if the platform reports it, median latency, nearest-rank P95 latency,
and peak traced Python allocations during the measured calls. Peak traced
allocations exclude native allocations and are not total process RSS.

## Measured result

Run on 2026-10-14 with Python 3.12.11 on macOS (reported platform string
`macOS-10.16-x86_64-i386-64bit`), x86_64, Intel Core i5 MacBook Pro with 8 GB
RAM. Python reported 8 logical CPUs and 8,589,934,592 bytes of system memory;
its processor string was `i386`, not the physical CPU model. Measurements:

| Calls | Median latency | P95 latency | Peak traced Python allocations |
| ---: | ---: | ---: | ---: |
| 25 measured (3 warm-up) | 11.413 ms | 12.419 ms | 91,824 bytes |

The measured run made zero provider requests. These values characterize only
the mocked local code path. They do not support a claim about Anthropic service
latency, answer quality, token consumption, or provider charges. Repeat the
benchmark on the target runtime before comparing results; this is one local
run, not a controlled before/after study.

The earlier Ollama benchmark is retained in
[PERFORMANCE_BASELINE.md](./PERFORMANCE_BASELINE.md) as historical data only.
