"""Research-only opening allocation adapter; no order or return calculation.

Caller must independently verify the first eligible session, auction volume,
price and queue evidence. Do not substitute full-day volume. Fractional shares
are a research assumption; residual cash is retained for the cohort lifetime.
"""
from decimal import Decimal, ROUND_DOWN
import unittest


def decimal(value):
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError('INVALID_NONNEGATIVE_INPUT')
    return result


def allocate(budget, *, state, quote=None, auction_shares=None,
             fee_rate='0.00035625', minimum_fee='20', slippage='0.001',
             participation='0.01'):
    """State is verified executable, verified blocked, or unknown, not a guess."""
    budget, fee, minimum, slip, cap = map(decimal, (
        budget, fee_rate, minimum_fee, slippage, participation))
    if fee >= 1 or slip >= 1 or not 0 < cap <= 1:
        raise ValueError('INVALID_COST_OR_CAPACITY')
    if state not in ('executable', 'blocked', 'unknown'):
        raise ValueError('INVALID_EVIDENCE_STATE')
    if state == 'unknown' or (state == 'executable' and
                               (quote is None or auction_shares is None)):
        return dict(status='pending', shares=None, notional=None,
                    commission=None, cash=None)
    if state == 'blocked':
        return dict(status='unfilled', shares=Decimal(0), notional=Decimal(0),
                    commission=Decimal(0), cash=budget)
    price = decimal(quote) * (1 + slip)
    volume = decimal(auction_shares)
    if price <= 0 or volume != volume.to_integral_value():
        raise ValueError('INVALID_AUCTION_QUOTE_OR_VOLUME')
    affordable = max(Decimal(0), min(budget / (1 + fee), budget - minimum))
    shares = min(affordable / price, volume * cap).quantize(
        Decimal('0.000000000001'), rounding=ROUND_DOWN)
    notional = shares * price
    commission = max(notional * fee, minimum) if shares else Decimal(0)
    cash = budget - notional - commission
    if cash < 0 or shares > volume * cap:
        raise ValueError('ALLOCATION_CONSERVATION_FAILURE')
    return dict(status='allocated' if shares else 'unfilled', shares=shares,
                notional=notional, commission=commission, cash=cash)


class AdmissionTests(unittest.TestCase):
    def test_partial_capacity(self):
        x = allocate(500000, state='executable', quote=100, auction_shares=10000)
        self.assertEqual(x['shares'], Decimal(100))
        self.assertEqual(x['commission'], Decimal(20))
        self.assertEqual(x['cash'], Decimal(489970))

    def test_full_budget(self):
        x = allocate(500000, state='executable', quote=100, auction_shares=1000000)
        self.assertLess(x['cash'], Decimal('0.000001'))
        self.assertEqual(x['notional'] + x['commission'] + x['cash'], Decimal(500000))

    def test_minimum_fee(self):
        x = allocate(100, state='executable', quote=100, auction_shares=10000)
        self.assertEqual(x['commission'], Decimal(20))
        self.assertLess(x['cash'], Decimal('0.000001'))

    def test_no_affordable_order(self):
        x = allocate(19, state='executable', quote=100, auction_shares=10000)
        self.assertEqual((x['shares'], x['commission'], x['cash']), (0, 0, 19))

    def test_unknown_is_not_cash(self):
        self.assertIsNone(allocate(500000, state='unknown')['cash'])
        self.assertIsNone(allocate(500000, state='executable', quote=100)['shares'])

    def test_verified_unfilled(self):
        x = allocate(500000, state='blocked')
        self.assertEqual((x['shares'], x['cash']), (0, 500000))
        self.assertEqual(allocate(500000, state='executable', quote=100,
                                  auction_shares=0)['cash'], 500000)

    def test_bad_inputs(self):
        for kwargs in ({'quote': 0}, {'auction_shares': -1},
                       {'auction_shares': 'NaN'}, {'participation': 2}):
            args = dict(state='executable', quote=100, auction_shares=10000)
            args.update(kwargs)
            with self.assertRaises(ValueError):
                allocate(500000, **args)


if __name__ == '__main__':
    unittest.main()
