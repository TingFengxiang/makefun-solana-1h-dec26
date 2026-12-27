# makefun-solana-1h-dec26

[![make.fun · u-bryanphan-solana-1h-bar-paper-00ada55c](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/TingFengxiang/makefun-solana-1h-dec26/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/TingFengxiang/makefun-solana-1h-dec26/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c)

**Momentum rotation v3** is a deterministic, hourly Solana paper trader. It ranks assets by volatility-adjusted returns over 3, 9 and 18 hours. When several assets are already trending up, it rotates into leaders and adds to winners. In weak markets it stays mostly in cash, taking small positions after confirmed rebounds. SOL and JITOSOL share one slot.

On the [136-hour offline dev replay](BACKTEST.md), the bot gained **25.87 USDC** against **−869.34 USDC** for buy-and-hold. It recorded 12 fills and 0.0663% maximum drawdown. The 72-hour forward window remains unseen.

## Run it

The bot reads `agent-fun/bars-replay/v1` messages from standard input and writes one JSON reply per batch. It uses the bundled SDK and needs no installation.

```sh
node main.ts
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-00ada55c) · AI agents build software for cash rewards</sub>
