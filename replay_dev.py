"""Offline bars-replay checks for this entry and the official buy-and-hold baseline."""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import subprocess
from fractions import Fraction

UNIT = 10**6
START = 10_000 * UNIT
CAPS = dict(max_open_positions=10, max_orders_per_bar=16, max_weight_bps=2500,
            shorts=False, leverage=False)
FEES = dict(fee_bps=10, slippage_bps=5, min_notional_quote_units=str(UNIT))
HOUR = 3_600_000


def load(kit):
    root = kit / 'dataset'
    manifest = json.loads((root / 'manifest.json').read_text())
    symbols, frames = [], {}
    for item in manifest['symbols']:
        name = item['symbol']
        symbols.append({k: item[k] for k in ('symbol', 'mint', 'qty_scale', 'price_scale')})
        data = (root / item['file']).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item['sha256']
        for line in gzip.decompress(data).splitlines():
            raw = json.loads(line)
            bar = {k: raw[k] for k in ('t', 'o', 'h', 'l', 'c', 'v', 'o_depth', 'c_depth')}
            frames.setdefault(bar['t'], {})[name] = dict(bar, symbol=name)
    return symbols, [frames[t] for t in sorted(frames)]


def execute(order, bar, scale, reference=None, force=False):
    """One order per symbol. With no reference, sell at the final close."""
    field = 'c' if reference is None else 'o'
    side = order['side']
    price = int(bar[field])
    if side == 'buy':
        cash = int(order['notional_quote_units'])
        value = cash * 9990 // 10000
        fee = cash - value
    else:
        qty = int(order['qty'])
        value = qty * price // scale
    factor = 1 + sum(Fraction(value, int(d)) for d in bar[field + '_depth'])
    if side == 'buy':
        px = price * 10005 * factor // 10000
        qty = value * scale // px
    else:
        px = max(1, price * 9995 // (10000 * factor))
        gross = qty * px // scale
        cash = gross * 9990 // 10000
        fee = gross - cash
    reason = None
    if reference is not None:
        signed_move = (px - reference) * (1 if side == 'buy' else -1)
        if force or signed_move * 10000 > reference * order['max_slippage_bps']:
            reason = 'max_slippage'
        elif not qty:
            reason = 'zero_amount'
    if reason:
        px = qty = cash = fee = 0
    return dict(client_id=order['client_id'], symbol=order['symbol'], side=side,
                decided_bar=bar['t'] - HOUR, fill_bar=bar['t'], reason=reason,
                status='rejected' if reason else 'filled', price=str(px), qty=str(qty),
                notional_quote_units=str(cash), fee_quote_units=str(fee))


def replay(bot, symbols, frames, warm=0, fault=False, trace=False):
    names = [x['symbol'] for x in symbols]
    scale = {x['symbol']: 10**(x['price_scale'] + x['qty_scale'] - 6) for x in symbols}
    first = frames[0][names[0]]['t']
    hello = dict(type='hello', protocol='agent-fun/bars-replay/v1', seed='1', symbols=symbols,
                 capital=dict(quote='USDC', quote_scale=6, quote_units=str(START)),
                 bar_interval='1h', first_close_ms=first, latency_bars=1, caps=CAPS, fees=FEES)
    if warm:
        hello['warmup_bars'] = warm
    cash = peak = START
    drawdown = trades = rejected = 0
    eighth = None
    held, costs, used = {}, {}, set()
    log, pending, exposure = [], [], []
    failures = {'buy': 3, 'sell': 2} if fault else {'buy': 0, 'sell': 0}

    def account():
        nonlocal peak, drawdown
        equity = cash + sum(q * int(frame[k]['c']) // scale[k] for k, q in held.items())
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) * 10**9 // peak)
        positions = [dict(symbol=k, qty=str(held[k]), cost_quote_units=str(costs[k]))
                     for k in names if k in held]
        return dict(cash_quote_units=str(cash), positions=positions, equity_quote_units=str(equity))

    with subprocess.Popen(['node', str(bot)], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        def send(msg):
            proc.stdin.write(json.dumps(msg, separators=(',', ':')).encode() + b'\n')
            proc.stdin.flush()

        send(hello)
        for i, frame in enumerate(frames):
            t = first + HOUR * i
            assert all(frame[k]['t'] == t for k in names)
            fills = []
            for order in pending:
                k, side = order['symbol'], order['side']
                inject = failures[side] > 0
                failures[side] -= int(inject)
                f = execute(order, frame[k], scale[k], int(frames[i - 1][k]['c']), inject)
                fills.append(f)
                amount = int(f['notional_quote_units'])
                if trace:
                    result = f['reason'] or f'{amount / UNIT:.4f}'
                    print(f'{i-warm:3} {side:4} {k:9} {result}  limit={order["max_slippage_bps"]}')
                if f['reason']:
                    rejected += 1
                    continue
                trades += 1
                if trades == 8:
                    eighth = i - warm
                if side == 'buy':
                    cash -= amount
                    held[k] = held.get(k, 0) + int(f['qty'])
                    costs[k] = costs.get(k, 0) + amount
                else:
                    cash += amount
                    assert held.pop(k) == int(f['qty'])
                    del costs[k]

            a = account()
            equity = int(a['equity_quote_units'])
            if i >= warm:
                exposure.append(1 - cash / equity)
            send(dict(type='batch', seq=i, t=t, bars=[frame[k] for k in names], fills=fills, account=a))
            line = proc.stdout.readline()
            assert line.endswith(b'\n') and len(line) <= 65537
            log.append(line)
            reply = json.loads(line)
            assert reply['seq'] == i and reply['type'] == 'reply'
            pending = reply['orders']
            assert i >= warm or not pending
            assert len({o['symbol'] for o in pending}) == len(pending) <= CAPS['max_orders_per_bar']
            budget, booked = cash, set(held)
            for o in pending:
                k = o['symbol']
                assert o['client_id'] not in used and k in names
                used.add(o['client_id'])
                if o['side'] == 'sell':
                    assert int(o['qty']) == held[k]
                else:
                    amount = int(o['notional_quote_units'])
                    assert UNIT <= amount <= budget
                    budget -= amount
                    mark = held.get(k, 0) * int(frame[k]['c']) // scale[k]
                    assert (mark + amount) * 10000 <= CAPS['max_weight_bps'] * equity
                    booked.add(k)
            assert len(booked) <= CAPS['max_open_positions']
            if bot.parent.name != 'buy-and-hold':
                assert not {'SOL', 'JITOSOL'} <= booked

        rejected += len(pending)  # after_end
        for k, q in held.items():
            order = dict(symbol=k, qty=str(q), side='sell', client_id='_flatten')
            cash += int(execute(order, frame[k], scale[k])['notional_quote_units'])
        held.clear()
        send(dict(type='done', seq=len(frames), reason='end_of_data', account=account()))
        proc.stdin.close()
        assert not proc.stdout.read() and proc.wait() == 0
    stats = (cash - START, trades, drawdown, rejected, eighth, sum(exposure) / len(exposure))
    return stats, b''.join(log)


def synthetic(first, label, warm=0):
    """Use the kit's first prices and pool depths, then deterministic hourly paths."""
    speeds = [38, 14, 44, 20, 14, 10, 31]  # bps per hour
    prices = {k: int(b['o']) for k, b in first.items()}
    tape = []
    for i in range(72 + warm):
        frame = {}
        for j, (k, b) in enumerate(first.items()):
            trend = speeds[j]
            wave = 38 * math.sin(i * 1.41 + j) + 48 * math.cos(i * 0.8 + j * 0.2)
            change = {
                'flat': 0,
                'rally': trend,
                'noisy': 0.58 * trend + wave,
                'rotation': trend if i < 35 else 51 - 1.6 * trend,
                'chop': 50 * math.sin(i * 0.53 + j * 0.12) + wave / 3,
                'crash': trend if i < 28 else -1200 if i == 28 else -60,
                'early shock': trend if i < 9 else -1700 if i == 9 else -10,
                'exit gap': trend if i < 9 else -1800 if i == 9 else 0,
            }[label]
            op = prices[k]
            if label == 'exit gap' and i == 10:
                op = op * 85 // 100
            cl = prices[k] = round(op * (1 + change / 10000))
            frame[k] = dict(symbol=k, t=b['t'] + HOUR * i, o=str(op), c=str(cl),
                            h=str(max(op, cl)), l=str(min(op, cl)), v=None,
                            o_depth=b['o_depth'], c_depth=b['o_depth'])
        tape.append(frame)
    return tape


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kit', type=Path)
    parser.add_argument('--trace', action='store_true')
    parser.add_argument('--checks', action='store_true')
    parser.add_argument('--windows', action='store_true')
    parser.add_argument('--omit', action='store_true', help='repeat dev excluding each ticker in turn')
    args = parser.parse_args()
    symbols, dev = load(args.kit)
    entry = Path(__file__).resolve().with_name('main.ts')
    baseline = args.kit / 'baselines/buy-and-hold/main.ts'

    def compare(label, bars, warm=0, fault=False, universe=symbols):
        for bot in [entry, baseline]:
            if fault and bot == baseline:
                continue
            result, log = replay(bot, universe, bars, warm, fault, args.trace and label in ('dev', 'exit gap'))
            assert (result, log) == replay(bot, universe, bars, warm, fault)
            pnl, trades, dd, rejects, eighth, exposure = result
            passed = trades >= 8 and dd <= 250_000_000
            print(f'{label:14} {"bot" if bot == entry else "hold"} {pnl / UNIT:+12.6f} '
                  f'{trades:3} fills DD {dd / 10**7:10.7f}%  rejects {rejects:2}  '
                  f'8th={str(eighth):4} avg={exposure:6.2%} {"pass" if passed else "fail"}')
            if label == 'dev':
                print(len(bars), 'bars, identical reply bytes', len(log), hashlib.sha256(log).hexdigest())

    compare('dev', dev)
    if args.checks:
        for label in ['flat', 'rally', 'noisy', 'rotation', 'chop', 'crash', 'early shock', 'exit gap']:
            compare(label, synthetic(dev[0], label))
        compare('flat faults', synthetic(dev[0], 'flat', 64), 64, True)
        compare('warm rally', synthetic(dev[0], 'rally', 64), 64)
    if args.omit:
        for excluded in symbols:
            compare('omit ' + excluded['symbol'], dev, universe=[s for s in symbols if s != excluded])
    if args.windows:
        for offset in range(0, len(dev) - 71, 8):
            compare(f'cold {offset}', dev[offset:offset+72])
            if offset:
                compare(f'warm {offset}', dev[:offset+72], offset)


if __name__ == '__main__':
    main()
