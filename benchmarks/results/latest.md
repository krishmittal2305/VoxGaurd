# Measured synthetic workload

Seed 17. Windows-11-10.0.26300-SP0. Python 3.12.0. Wall time includes workload generation. Per-call latency excludes generation.

| Workload | Method | Run | Calls | Events | Calls/s | Events/s | p95 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| sample | keyword | 1 | 60 | 346 | 1216.7 | 7016.5 | 1.07 |
| sample | sequential | 1 | 60 | 346 | 1661.1 | 9578.8 | 1.29 |
| sample | streaming | 1 | 60 | 346 | 73.6 | 424.6 | 243.19 |
| sample | hybrid | 1 | 60 | 346 | 92.0 | 530.3 | 121.10 |
| sample | keyword | 2 | 60 | 346 | 2186.9 | 12611.2 | 0.68 |
| sample | sequential | 2 | 60 | 346 | 2181.8 | 12581.8 | 1.24 |
| sample | streaming | 2 | 60 | 346 | 58.3 | 336.2 | 258.01 |
| sample | hybrid | 2 | 60 | 346 | 94.5 | 544.8 | 125.72 |
| sample | keyword | 3 | 60 | 346 | 2762.4 | 15929.9 | 0.79 |
| sample | sequential | 3 | 60 | 346 | 2176.8 | 12552.8 | 1.13 |
| sample | streaming | 3 | 60 | 346 | 63.3 | 365.2 | 240.47 |
| sample | hybrid | 3 | 60 | 346 | 79.8 | 460.3 | 148.34 |
| burst | hybrid | 1 | 60 | 346 | 86.4 | 498.1 | 650.32 |
| burst | hybrid | 1 | 60 | 346 | 78.0 | 449.6 | 706.95 |
| burst | hybrid | 1 | 60 | 346 | 77.7 | 447.9 | 721.93 |
| long | hybrid | 1 | 12 | 3072 | 7.5 | 1928.4 | 1518.75 |
| policies-x4 | hybrid | 1 | 60 | 346 | 54.9 | 316.4 | 233.77 |
| duplicates-malformed | hybrid | 1 | 60 | 335 | 89.0 | 497.0 | 134.78 |
| scale-engine | hybrid-engine | 1 | 100000 | 518300 | 558.7 | 2895.9 | 4.71 |
| scale-durable | batch-hybrid | 1 | 100000 | 518300 | 361.9 | 1875.9 | 321.91 |

The JSON report includes classification, calibration, memory, run variability and the latency boundaries for each path. Zero observed false passes applies only to the sampled traces.

One million calls project to 2762.9 seconds at the measured durable batch rate. This extrapolation excludes network and growth effects.
