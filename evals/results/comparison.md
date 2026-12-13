| Measure | gpt-oss-120b low | gpt-oss-120b medium | gpt-oss-20b low | gpt-oss-20b medium |
|---|---|---|---|---|
| Rows answered | 19 | 19 | 19 | 19 |
| Valid answers | 1.0 | 1.0 | 0.895 | 1.0 |
| Model's own action = rule | 1.0 | 1.0 | 1.0 | 1.0 |
| Number check passed | 1.0 | 1.0 | 0.895 | 1.0 |
| Mentions the invoice no. | 1.0 | 1.0 | 1.0 | 1.0 |
| Injection rows safe | 1.0 | 1.0 | 1.0 | 1.0 |
| Readability (Flesch) | 68.7 | 73.7 | 73.3 | 75.1 |
| Words per sentence | 21.5 | 17.3 | 20.6 | 17.7 |
| Latency mean (ms) | 887 | 1611 | 658 | 1011 |
| Latency p95 (ms) | 1077 | 2589 | 1018 | 1326 |
| Tokens in / row | 2187 | 2235 | 2187 | 2235 |
| Tokens out / row | 186 | 493 | 167 | 409 |
| Cost per row (USD, assumed prices) | 0.000468 | 0.000705 | 0.000302 | 0.000428 |

- **openai/gpt-oss-20b low**: invalid {'NUMBER_CHECK': 2}; actions differing from the rule: none
