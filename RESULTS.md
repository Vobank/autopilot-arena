# Arena reports (arena.py report, every folder)

### diag

```
model    task          arm   n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
unknown  rate-limiter  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
```

### diag2

```
model    task          arm   n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
unknown  rate-limiter  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
```

### diet-20261202/inilite-with-diet

```
model   task     arm   n  err  score  sd   min  max  wall_s  solve_s  calls  ctx0     tokens       tok@solve    after%  $total  $/run  x$  note
sonnet  inilite  with  3  0    1.0    0.0  1.0  1.0  873.9   868.133  70.0   40510.0  7402889.667  7402889.667  0%      7.1117  2.371  -   n<5: not publishable; 1: autopilot NOT engaged
```

### diet-20261202/inilite-with-main

```
model   task     arm   n  err  score  sd   min  max  wall_s   solve_s  calls   ctx0     tokens       tok@solve    after%  $total  $/run  x$  note
sonnet  inilite  with  3  0    1.0    0.0  1.0  1.0  594.133  588.0    54.333  49979.0  5632106.667  5632106.667  0%      5.6091  1.87   -   n<5: not publishable; 1: autopilot NOT engaged
```

### diet-20261202/inilite-without

```
model   task     arm      n  err  score  sd   min  max  wall_s   solve_s  calls  ctx0       tokens      tok@solve   after%  $total  $/run  x$    note
sonnet  inilite  without  3  0    1.0    0.0  1.0  1.0  190.067  146.467  13.0   25777.667  604602.667  604602.667  0%      1.2801  0.427  x1.0  n<5: not publishable
```

### diet-20261202/semver-with-diet

```
model   task    arm   n  err  score  sd   min  max  wall_s   solve_s  calls   ctx0       tokens       tok@solve    after%  $total  $/run  x$  note
sonnet  semver  with  3  0    1.0    0.0  1.0  1.0  173.867  168.067  22.333  38700.333  1292213.667  1292213.667  0%      1.5243  0.508  -   n<5: not publishable
```

### haiku

```
model  task    arm      n  err  score  sd     min     max  wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$    note
haiku  semver  with     2  0    0.971  0.042  0.9412  1.0  249.1   227.1    19.5   47598.0  1429193.5  1429193.5  0%      0.0862  0.043  x1.2  n<5: not publishable; 2: autopilot NOT engaged
haiku  semver  without  2  0    1.0    0.0    1.0     1.0  273.7   263.15   16.5   25686.5  969422.0   969422.0   0%      0.075   0.037  x1.0  n<5: not publishable
```

### main-20261201/haiku

```
model  task    arm      n  err  score  sd   min  max  wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$     note
haiku  cron    with     5  0    1.0    0.0  1.0  1.0  672.1   665.4    65.8   49055.6  7869370.8  7869370.8  0%      4.5018  0.9    x19.6  1: autopilot NOT engaged
haiku  cron    without  5  0    1.0    0.0  1.0  1.0  261.32  256.32   16.6   25749.8  1107653.8  1107653.8  0%      0.2304  0.046  x1.0
haiku  semver  with     5  0    1.0    0.0  1.0  1.0  695.32  688.92   76.0   48946.2  9674696.8  9674696.8  0%      6.9926  1.399  x35.9
haiku  semver  without  5  0    1.0    0.0  1.0  1.0  185.02  180.68   16.2   25696.6  944560.6   944560.6   0%      0.1929  0.039  x1.0
```

### main-20261201/sonnet

```
model   task    arm      n  err  score  sd     min    max  wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$    note
sonnet  cron    with     5  0    1.0    0.0    1.0    1.0  289.52  274.5    35.2   48240.6  2827095.2  2827095.2  0%      4.517   0.903  x3.7
sonnet  cron    without  5  0    0.997  0.006  0.987  1.0  104.82  48.62    7.2    24928.2  270030.0   270030.0   0%      1.2301  0.246  x1.0
sonnet  semver  with     5  0    1.0    0.0    1.0    1.0  271.5   265.52   30.8   48144.4  2440952.2  2440952.2  0%      3.5418  0.708  x3.1
sonnet  semver  without  5  0    1.0    0.0    1.0    1.0  90.36   45.08    7.4    24874.6  270421.8   270421.8   0%      1.154   0.231  x1.0
```

### pilot

```
model   task          arm      n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0  tokens    tok@solve  after%  $total  $/run  x$    note
sonnet  md2html       with     1  0    1.0    -   1.0  1.0  41.5    -        -      -     218186.0  -          -       0.1481  0.148  x2.1  n<5: not publishable
sonnet  md2html       without  1  0    1.0    -   1.0  1.0  27.8    -        -      -     108499.0  -          -       0.0699  0.07   x1.0  n<5: not publishable
sonnet  rate-limiter  with     1  0    1.0    -   1.0  1.0  29.8    -        -      -     212658.0  -          -       0.1306  0.131  x1.7  n<5: not publishable
sonnet  rate-limiter  without  1  0    1.0    -   1.0  1.0  27.6    -        -      -     130363.0  -          -       0.0749  0.075  x1.0  n<5: not publishable
sonnet  todo-cli      with     1  0    1.0    -   1.0  1.0  60.3    -        -      -     429752.0  -          -       0.2165  0.216  x2.6  n<5: not publishable
sonnet  todo-cli      without  1  0    1.0    -   1.0  1.0  33.4    -        -      -     185706.0  -          -       0.0826  0.083  x1.0  n<5: not publishable
```

### v2

```
model   task    arm      n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0     tokens    tok@solve  after%  $total  $/run  x$    note
sonnet  semver  with     1  0    1.0    -   1.0  1.0  147.0   140.9    11.0   46604.0  637474.0  637474.0   0%      0.3661  0.366  x1.4  n<5: not publishable; 1: autopilot NOT engaged
sonnet  semver  without  1  0    1.0    -   1.0  1.0  204.2   138.2    8.0    24861.0  258959.0  258959.0   0%      0.2556  0.256  x1.0  n<5: not publishable
```

### v2-20261202/inilite-with-diet2

```
model   task     arm   n  err  score  sd   min  max  wall_s  solve_s  calls   ctx0       tokens       tok@solve    after%  $total  $/run  x$  note
sonnet  inilite  with  3  0    1.0    0.0  1.0  1.0  736.6   729.9    39.667  40689.667  4132808.667  4132808.667  0%      5.055   1.685  -   n<5: not publishable
```

### v2-20261202/minisql-with-diet2

```
model   task     arm   n  err  score  sd     min     max  wall_s   solve_s  calls   ctx0       tokens       tok@solve    after%  $total  $/run  x$  note
sonnet  minisql  with  3  0    0.996  0.004  0.9937  1.0  965.967  958.033  45.333  47058.667  5793545.667  5793545.667  0%      6.8407  2.28   -   n<5: not publishable
```

### v2-20261202/minisql-without

```
model   task     arm      n  err  score  sd     min     max  wall_s   solve_s  calls   ctx0     tokens       tok@solve    after%  $total  $/run  x$    note
sonnet  minisql  without  3  0    0.998  0.004  0.9937  1.0  343.867  225.2    15.333  29052.0  1007642.667  1007642.667  0%      2.4196  0.807  x1.0  n<5: not publishable
```

### v3

```
model   task    arm   n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0     tokens      tok@solve   after%  $total  $/run  x$  note
sonnet  semver  with  1  0    1.0    -   1.0  1.0  780.8   775.3    146.0  46784.0  18801561.0  18801561.0  0%      3.009   3.009  -   n<5: not publishable
```

### v3-20261202/minisql-with-diet3

```
model    task     arm   n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
sonnet   minisql  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
unknown  minisql  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
```

### v3b-20261202/minisql-with-diet3

```
model   task     arm   n  err  score  sd     min     max  wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.997  0.004  0.9937  1.0  639.35  634.0    27.0   47436.0  2805490.5  2805490.5  0%      3.3594  1.68   -   n<5: not publishable
```

### v4-20261203/minisql-with-diet4

```
model   task     arm   n  err  score  sd     min     max     wall_s   solve_s  calls  ctx0     tokens       tok@solve    after%  $total  $/run  x$  note
sonnet  minisql  with  3  0    0.99   0.004  0.9874  0.9937  946.833  940.5    45.0   47737.0  5641239.667  5641239.667  0%      7.8883  2.629  -   n<5: not publishable
```

### v4-20261203/minisql-with-sonnetrev

```
model   task     arm   n  err  score  sd     min     max  wall_s   solve_s  calls   ctx0       tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  3  0    0.996  0.004  0.9937  1.0  901.633  891.867  35.667  47785.667  4757272.0  4757272.0  0%      6.5311  2.177  -   n<5: not publishable
```

### v5-20261203/minisql-with-diet5

```
model   task     arm   n  err  score  sd     min     max     wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.991  0.004  0.9874  0.9937  977.8   972.3    35.5   48039.5  4501420.0  4501420.0  0%      4.222   2.111  -   n<5: not publishable
```

### v6-20261204-failed-401/minisql-with-main6-haiku

```
model  task     arm   n  err  score  sd   min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
haiku  minisql  with  2  0    0.0    0.0  0.0  0.0  3.6     0.0      1.0    0.0   0.0     0.0        -       0       0.0    -   n<5: not publishable; 2: autopilot NOT engaged
```

### v6-20261204-failed-401/minisql-with-main6-sonnet

```
model   task     arm   n  err  score  sd   min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.0    0.0  0.0  0.0  3.8     0.0      1.0    0.0   0.0     0.0        -       0       0.0    -   n<5: not publishable; 2: autopilot NOT engaged
```

### v6-20261204/minisql-with-main6-sonnet

```
model    task     arm   n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
sonnet   minisql  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0.5841  0.584  -   n<5: not publishable
unknown  minisql  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
```

### v6-20261205-failed-killed/minisql-with-main6-sonnet

```
model    task     arm   n  err  score  sd  min  max  wall_s  solve_s  calls  ctx0  tokens  tok@solve  after%  $total  $/run  x$  note
sonnet   minisql  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
unknown  minisql  with  0  0    -      -   -    -    -       -        -      -     -       -          -       0       -      -   n<5: not publishable
```

### v7-20261205/minisql-with-lanes1-sonnet

```
model   task     arm   n  err  score  sd     min     max  wall_s   solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.997  0.004  0.9937  1.0  1070.25  524.45   38.5   42942.5  4662768.5  1934749.5  57%     4.5913  2.296  -   n<5: not publishable
```

### v7-20261205/minisql-with-lanes3-sonnet

```
model   task     arm   n  err  score  sd     min     max  wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.994  0.009  0.9874  1.0  1069.4  345.8    42.0   42927.0  4673375.5  1368998.5  69%     4.2313  2.116  -   n<5: not publishable
```

### v7-20261205/minisql-with-lanes6-sonnet

```
model   task     arm   n  err  score  sd   min     max     wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.987  0.0  0.9874  0.9874  741.3   350.05   33.5   42942.0  3865939.0  1321381.0  66%     3.5641  1.782  -   n<5: not publishable
```

### v7-20261205/minisql-with-lanes10-sonnet

```
model   task     arm   n  err  score  sd     min     max     wall_s  solve_s  calls  ctx0     tokens     tok@solve  after%  $total  $/run  x$  note
sonnet  minisql  with  2  0    0.991  0.004  0.9874  0.9937  889.95  373.95   37.0   42934.5  4296943.5  1764783.0  60%     4.0688  2.034  -   n<5: not publishable
```

### v8-20261210-commonmark

```
model   task        arm      n  err  score  sd     min     max  wall_s  solve_s  calls   ctx0       tokens      tok@solve   after%  $total  $/run  x$    qual   eff   note
sonnet  commonmark  with     3  0    1.0    0.0    1.0     1.0  1464.1  447.333  23.667  31676.0    3678942.0   937841.333  72%     5.1581  1.719  x2.7  0.8    x1.2  n<5: not publishable
sonnet  commonmark  without  3  0    0.999  0.002  0.9969  1.0  461.1   292.4    11.333  24058.667  605759.333  515225.333  14%     1.9081  0.636  x1.0  0.433  x1.0  n<5: not publishable
```

Per run (`arena.py report --long`; judge = blind quality score / 10; "1st done" = the first time the agent tried to end its turn):

| run | arm | model | score | stop min | 1st done min | cost $ | judge |
|---|---|---|---|---|---|---|---|
| commonmark-with-1 | with | sonnet | 100.0% | 22.2 | 7.3 | 1.79 | 0.8 |
| commonmark-with-2 | with | sonnet | 100.0% | 28.7 | 11.8 | 1.94 | 0.8 |
| commonmark-with-3 | with | sonnet | 100.0% | 22.3 | 6.6 | 1.43 | 0.8 |
| commonmark-without-1 | without | sonnet | 100.0% | 4.1 | 4.1 | 0.58 | 0.5 |
| commonmark-without-2 | without | sonnet | 99.7% | 3.9 | 3.9 | 0.59 | 0.4 |
| commonmark-without-3 | without | sonnet | 100.0% | 15.0 | 7.0 | 0.74 | 0.4 |
