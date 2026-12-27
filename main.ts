import { BPS, runBars, type Bar, type BarsState, type Batch, type OrderInput } from './vendor/makefun-bars.ts';

// Momentum rotation v3. Signals are dimensionless, order accounting is in raw units.
const cluster = (name: string) => name === 'JITOSOL' ? 'SOL' : name;
const clamp = (x: number, lo: number, hi: number) => Math.max(lo, Math.min(x, hi));
const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);
const closes = new Map<string, number[]>();

function measure(bar: Bar) {
  const symbol = bar.symbol;
  const path = closes.get(symbol) ?? [];
  const price = Number(bar.c);
  path.push(price);
  if (path.length > 19) path.shift();
  closes.set(symbol, path);

  const steps = path.slice(1).map((p, i) => p / path[i] - 1);
  const n = steps.length;
  const sigma = Math.max(0.002, Math.sqrt(sum(steps.map(x => x * x)) / Math.max(1, n)));
  const move = (k: number) => price / path[Math.max(0, n - k)] - 1;
  const scaled = (k: number) => move(k) / (sigma * Math.sqrt(clamp(n, 1, k)));

  // Exclude the fast leg. How much of the earlier movement was directional?
  const before = steps.slice(0, -3);
  const persistence = sum(before) / Math.max(sigma, sum(before.map(Math.abs)));
  const fast = scaled(3), core = scaled(9), slow = scaled(18);
  const score = (fast + 2 * core + 2 * slow) / 5 + persistence * 0.3;
  // Compare disjoint blocks so a rise back to the same trading range doesn't
  // look like a new trend. Short histories use smaller blocks.
  const width = Math.floor(path.length / 3);
  const block = (i: number) => sum(path.slice(path.length - (i + 1) * width, path.length - i * width));
  const staircase = width >= 2 && block(1) > block(2) * (1 + 0.5 * sigma) && block(0) > block(1);
  const up = n >= 6 && staircase && persistence > 0.15 && move(9) > 0.005 && slow > 0 && core > 0.45;
  const eligible = up && score > 0.7 && fast > 0 && move(1) < 2.6 * sigma;

  // Look for a washout followed by two rising closes. Don't chase a full recovery.
  let bounce = 0;
  if (n >= 10 && steps[n - 1] > 0 && steps[n - 2] > 0) {
    const bottom = path[n - 2];
    const loss = 1 - bottom / Math.max(...path.slice(-15, -2));
    const repair = price / bottom - 1;
    const declines = before.slice(-6).filter(x => x < 0).length;
    if (declines >= 4 && loss > Math.max(0.03, sigma * 3) &&
        repair > sigma * 0.6 && repair < loss * 0.5) bounce = (loss - repair) / sigma;
  }
  // Smoothed support for holding through a weak fast leg. Entry is stricter.
  const supported = width >= 2 && slow > 0.4 && block(0) > block(1);
  return { symbol, group: cluster(symbol), price, sigma, fast, core, score, up, eligible, bounce, n, supported };
}
type Signal = ReturnType<typeof measure>;

function market(signals: Signal[]) {
  const seen = new Set<string>();
  const representatives = signals.filter(s => {
    if (seen.has(s.group)) return false;
    seen.add(s.group);
    return true;
  });
  const rising = representatives.filter(s => s.up);
  const strong = rising.filter(s => s.n >= 10 && s.score >= 1 && s.fast > 0).length >= 4;
  const count = strong ? 4 : rising.length >= 4 ? 3 : 0;
  const picks = representatives.filter(s => s.eligible).slice(0, count);
  const cutoff = count && picks.length === count ? picks[count - 1].score : -Infinity;
  const weak = representatives.filter(s => s.supported).length < 3;
  return { strong, count, picks, cutoff, weak };
}

type Style = 'trend' | 'dip' | 'probe';
type Ticket = { style: Style; sigma: number };
type Holding = Ticket & { start: number; peak: number; attempts: number; added: boolean };
const pendingBuys = new Map<string, Ticket>();
const book = new Map<string, Holding>();
const restUntil = new Map<string, number>();
const missed = new Map<string, number>();
let filled = 0;
let peakEquity = 0n;
let halted = false;

function settle(batch: Batch) {
  for (const f of batch.fills) {
    const name = f.symbol;
    if (f.status !== 'filled') {
      if (f.side === 'buy') missed.set(name, (missed.get(name) ?? 0) + 1);
      continue;
    }
    filled++;
    const current = book.get(name);
    if (f.side === 'sell') {
      if (current?.style !== 'probe') restUntil.set(cluster(name), batch.seq + 2);
      book.delete(name);
    } else if (current) {
      current.added = true;
    } else {
      const ticket = pendingBuys.get(f.client_id)!;
      book.set(name, { ...ticket, start: batch.seq, peak: Number(f.price), attempts: 0, added: false });
    }
  }
  pendingBuys.clear();
}

function shouldClose(h: Holding, s: Signal, age: number, gain: number, m: ReturnType<typeof market>) {
  h.peak = Math.max(h.peak, s.price);
  const dip = h.style === 'dip';
  const backed = !dip && s.supported && !m.weak;
  const stop = clamp(h.sigma * (dip ? 1.4 : 2.1), backed ? 0.016 : 0.011, 0.038);
  const trail = clamp(h.sigma * (backed ? 3 : 1.5), backed ? 0.019 : 0.013, 0.045);
  if (gain <= -stop || s.price / h.peak <= 1 - trail) return true;
  if (dip) return age >= 5 || gain >= Math.max(0.014, h.sigma * 1.7);
  if (s.core < 0 || (!backed && (s.fast < -0.8 || (m.weak && s.fast <= 0)))) return true;
  if (age >= 3 && s.score + 0.4 < m.cutoff) return true;
  return (age >= 8 && gain < 0.004 && !backed) || (age >= 20 && !s.supported);
}

function trade(state: BarsState, batch: Batch): OrderInput[] {
  const signals = batch.bars.map(measure).sort((a, b) =>
    b.score - a.score || (a.symbol < b.symbol ? -1 : 1));
  if (state.warmingUp) return [];
  settle(batch);
  const m = market(signals);
  const { caps, fees, capital } = state.hello;
  if (!peakEquity) peakEquity = BigInt(capital.quote_units);
  if (state.equity > peakEquity) peakEquity = state.equity;
  if (state.equity * 1000n <= peakEquity * 935n) halted = true;

  const orders: OrderInput[] = [];
  const impact = (name: string, size: bigint) => Number(state.impactBps(name, size) ?? 0n);
  const occupied = new Set([...state.positions.keys()].map(cluster));
  for (const [symbol, p] of state.positions) {
    if (orders.length >= caps.max_orders_per_bar) break;
    const h = book.get(symbol)!;
    const mark = state.value(symbol, p.qty);
    const s = signals.find(x => x.symbol === symbol);
    const age = batch.seq - h.start + 1;
    if (h.attempts || halted || h.style === 'probe' ||
        (s && shouldClose(h, s, age, Number(mark) / Number(p.cost) - 1, m))) {
      // Latch exits until confirmed, even if the signal reverses on a refused sale.
      const gap = [1000, 2500, 6000, 10000][Math.min(3, h.attempts++)];
      orders.push({ side: 'sell', symbol, qty: p.qty,
        max_slippage_bps: Math.min(10000, gap + fees.slippage_bps + impact(symbol, mark)) });
    }
  }

  let available = state.cash;
  const testSize = 5n * 10n ** BigInt(capital.quote_scale);
  function buy(s: Signal, style: Style, weight: number) {
    const { group, symbol, sigma } = s;
    if (orders.length >= caps.max_orders_per_bar) return false;
    const probe = style === 'probe';
    const p = state.positions.get(symbol);
    const bps = Math.floor(weight * clamp(0.009 / sigma, 0.3, 1));
    let size = probe ? testSize : state.equity * BigInt(bps) / BPS;
    if (p) {
      const h = book.get(symbol)!;
      if (style !== 'trend' || h.style !== 'trend' || h.attempts || h.added ||
          !m.strong || batch.seq - h.start < 2) return false;
      const value = state.value(symbol, p.qty);
      size -= value;
      if (value * 1000n < p.cost * 1006n || size * 25n < state.equity) return false;
    } else {
      if (occupied.has(group) || occupied.size >= caps.max_open_positions) return false;
      if (!probe && batch.seq < (restUntil.get(group) ?? 0)) return false;
      if (style === 'trend' && occupied.size >= m.count) return false;
    }
    // Neither pending sales nor their capital are available for reuse.
    const budget = probe ? available : available - 2n * testSize;
    if (size > budget) size = budget;
    const room = state.weightRoom(symbol);
    if (size > room) size = room;
    if (size < BigInt(fees.min_notional_quote_units) || (!probe && size * 100n < state.equity)) return false;
    const cost = impact(symbol, size);
    if (!probe && cost > 20) return false;
    const gap = probe ? 350 : Math.ceil(clamp(12500 * sigma, 65, 180));
    const client_id = state.clientId();
    orders.push({ side: 'buy', symbol, client_id, notional_quote_units: size,
      max_slippage_bps: Math.min(10000, gap + fees.slippage_bps + cost) });
    pendingBuys.set(client_id, { style, sigma });
    available -= size;
    occupied.add(group);
    return true;
  }

  if (!halted) {
    for (const s of m.picks) buy(s, 'trend', m.strong ? 2300 : 1250);
    if (!m.count && !occupied.size) {
      const dips = signals.filter(s => s.bounce > 0).sort((a, b) => b.bounce - a.bounce);
      for (const s of dips) if (buy(s, 'dip', 750)) break;
    }
  }

  // Four checkpoints by hour 48, leaving a day for retries. Count only actual fills.
  const elapsed = batch.seq - state.warmupBars + 1;
  const due = Math.min(8, 2 * Math.floor(elapsed / 12));
  const closingProbe = [...book.values()].some(h => h.style === 'probe' && h.attempts === 1);
  if (filled < due && !closingProbe && (!pendingBuys.size || elapsed >= 48)) {
    const candidates = signals.slice().sort((a, b) =>
      (missed.get(a.symbol) ?? 0) - (missed.get(b.symbol) ?? 0) ||
      a.sigma - b.sigma || impact(a.symbol, testSize) - impact(b.symbol, testSize));
    for (const s of candidates) if (buy(s, 'probe', 0)) break;
  }
  return orders;
}

await runBars({ onBatch: trade });
