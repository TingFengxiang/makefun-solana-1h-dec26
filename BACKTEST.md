# Momentum rotation v3 · offline backtest

The bot finished with **10,025.872964 USDC** from 10,000 USDC over 136 hourly dev bars without warmup. Its advantage over the kit baseline was **895.211360 USDC**. These are local replay estimates. The official CLI stopped before running either strategy.

| Entry | Net PnL (USDC) | Filled trades | Rejections | Max drawdown | ≥8 fills | ≤25% drawdown |
|---|---:|---:|---:|---:|---|---|
| Selected bot | +25.872964 | 12 | 0 | 0.0663181% | Pass | Pass |
| Kit buy-and-hold | −869.338396 | 7 | 0 | 10.9183089% | Fail | Pass |

The bot averaged 0.68% invested. Its four rebound trades were in WIF, RAY, SOL and FARTCOIN. Two 5 USDC round trips in WETH accounted for the other four fills. The eighth fill arrived at scored index 45. No trend position opened on this sample, so the rising-market tests below matter for evaluating rotation.

## Reproduce

Run from the entry directory. The first two commands after setup show the official grading attempts. Both returned `makefun grade-local: git init: spawnSync git EPERM` when the sandbox blocked the grader's own scratch repository. The last command runs the offline fallback, including the extra checks.

```sh
bot="$PWD"
kit="/home/hatch/workspace/goals/taskbounty/hidden_files/makefun/hard20261226/kit-u-bryanphan-solana-1h-bar-paper-00ada55c/u-bryanphan-solana-1h-bar-paper-00ada55c-kit"
export TMPDIR="$bot"
(cd "$kit" && node cli/makefun.mjs grade-local --kit . --bot "$bot" --driver process --worktree --json)
(cd "$kit" && node cli/makefun.mjs grade-local --kit . --bot "$kit/baselines/buy-and-hold" --driver process --worktree --json)
python3 -B replay_dev.py "$kit" --trace --checks --windows --omit
```

For a quick dev comparison, run `python3 -B replay_dev.py "$kit"`. Use Python with assertions enabled. The helper checks the compressed bars against the kit manifest and starts the actual TypeScript bot and kit baseline in separate Node processes. It sends the protocol over pipes. Each decision sees only completed bars, the current account and the previous orders' resolutions.

The helper uses integer micro-USDC and each instrument's price and quantity scales. Orders execute at the next open. A buy spends the amount remaining after a 10 bps fee. A sell pays 10 bps on gross proceeds. For trade value A and pool depths D, the impact factor is `1 + sum(A / D)` over all hops. The buy price is the open times 1.0005 times that factor. The sell price is the open times 0.9995 divided by it. The helper truncates prices, quantities and net amounts as in the kit engine and checks each fill against the allowed move from the decision close. Drawdown uses starting capital, scored closing equity and final cash. Final liquidation at the last close and its depth affects PnL and drawdown but adds no qualifying trades.

The replay covers complete hourly tapes, one order per symbol per reply and full exits, including positions built through multiple buys. It asserts cash and cap compliance, unique IDs, warmup silence and the bot's SOL/JITOSOL exclusion. It does not implement every protocol rejection, missing-bar simulation or competition ranking.

## Iterations

Each version was written and replayed before the next change. The last row is the shipped code.

| Version | Dev PnL (USDC) | Fills | Dev max drawdown | Sideways PnL | Noisy rally PnL | Steady rally PnL |
|---|---:|---:|---:|---:|---:|---:|
| Initial momentum and persistence filter | +15.045474 | 14 | 0.1553677% | −456.42 | +146.49 | +2,172.17 |
| Revision 1 · rising block averages and staged exposure | +25.872964 | 12 | 0.0663181% | −31.34 | +146.49 | +2,093.96 |
| Revision 2 · separate holding criteria | +25.872964 | 12 | 0.0663181% | −31.34 | +914.50 | +2,093.96 |

1. The initial ranking weighted volatility-adjusted 3-, 9- and 18-hour returns by 20%, 40% and 40%. It rewarded directional movement before the most recent three hours. Repeated reversals still produced 42 fills on the sideways tape. On dev, one RAY trend trade lost 10.82 USDC. Four orders on the final bar expired.
2. Revision 1 required rising average closes across three nonoverlapping blocks of up to six observations each. It deferred full exposure until at least ten returns were available. This reduced sideways trading to eight fills and cut early-shock drawdown from 15.83% to 6.46%. It gave up some upside in a straight rally.
3. Revision 2 kept the stricter entry rule but allowed a short pullback while at least three groups retained support and the holding's recent average and longer momentum were positive. The noisy rally went from 43 fills to 10. Dev was unchanged. This version retained the sideways improvement and made the largest gain on a noisy advance, though buy-and-hold still led there.

## Position and execution choices

- Hourly risk is the root mean square of up to 18 returns with a 0.2% floor. Above 0.9% hourly risk, target weights shrink inversely down to 30% of their usual size. The score also rewards earlier net movement relative to total absolute movement, excluding the latest three returns.
- SOL and JITOSOL share one vote and position. Four advancing groups allow up to three 12.5% targets. Four strong groups allow up to four 23% targets. A leader can receive one addition in strong breadth after two bars, with at least 0.6% unrealized gain and a target shortfall of at least 4% of equity.
- A challenger can displace a holding after three bars if the last qualifying leader beats its score by over 0.4. Negative medium momentum, loss limits, trailing stops and time checks on stalled positions can also trigger exits. Without enough breadth, the bot can take a single rebound of up to 7.5% after a decline exceeding both 3% and three times hourly risk, followed by two rising closes. Rebounds have a five-bar limit.
- Ordinary entries skip estimated impact above 20 bps and allow 65–180 bps of adverse gap plus modeled slippage and estimated impact. Protective sells stay queued and widen from 1,000 to 2,500, 6,000 and finally 10,000 bps of gap allowance, subject to the protocol ceiling. Only reported fills change the position records.
- A 6.5% decline from peak equity triggers liquidation and blocks further strategy entries. Probes stay active. Every 12 scored bars through hour 48, two more fills are due. When behind, the bot uses 5 USDC probes, deprioritizing symbols with rejected buys. The remaining day allows retries. Gaps and persistent rejections can still defeat the guardrails.

## Robustness checks

All synthetic tests have 72 scored bars. They start from kit prices and fixed first-open depths, with deterministic price paths defined in `synthetic()`. Warm cases prepend 64 bars. PnL is in USDC.

| Scenario | Bot | Buy-and-hold | Bot fills | Bot max drawdown |
|---|---:|---:|---:|---:|
| Flat | −0.06 | −42.15 | 8 | 0.0006% |
| Flat, warm, five injected refusals | −0.06 | — | 8 | 0.0006% |
| Steady rally | +2,093.96 | +1,884.08 | 9 | 0.2654% |
| Steady rally, warm | +2,404.23 | +1,884.08 | 8 | 0.2700% |
| Noisy rally | +914.50 | +1,022.73 | 10 | 0.6057% |
| Leadership change | +1,444.98 | +1,309.94 | 12 | 0.1923% |
| Sideways cycle | −31.34 | −48.95 | 8 | 0.3134% |
| Rally, 12% crash, continued decline | −619.58 | −2,769.46 | 11 | 11.2908% |
| Early 17% shock | −627.10 | −2,077.68 | 8 | 6.4602% |
| Early 18% shock, then 15% opening gap down | −1,127.29 | −2,921.05 | 8 | 11.4520% |

Average exposure reached 80.64% in the steady rally and 91.52% with warmup. Both flat runs reached eight fills at scored index 49, even with the first three buys and two sells refused in the warm case. In the gap test all three protective sales were rejected at index 10, filled on retry at 11 and a probe completed the floor at 49 while the brake was active.

The rolling check starts 72-hour windows every eight hours from offset 0 to 64, cold and with all earlier bars as warmup where available. All 17 passed both guardrails and 15 beat buy-and-hold. Both misses were at offset 24, where the baseline gained 382.07 USDC against −49.04 cold and +15.51 warm. The first 72 bars yielded +15.42 versus −686.14. The last 72 with warmup yielded +10.31 versus −311.77.

Removing each symbol in turn gave seven positive dev results ranging from +10.68 to +25.90 USDC, with 10–12 fills each. These overlapping samples reuse the same dev prices. Synthetic paths also informed the revisions. Neither exercise predicts the unseen forward window.

## Determinism

For every case, the helper compares two independent runs' complete stdout byte strings and metrics. All matched. On Node v24.22.1 the selected bot produced 136 replies totaling 6,361 bytes, including newlines. Their SHA-256 digest was `20178539b101f679b63f84385969ba8056b94827141d15b3e5d52633394c24e5`. The baseline's 5,962 bytes hashed to `8d0d04562835fdf3129eebe4e462fcce0a8b10707ee78bfa26bd84261879fda0`.
