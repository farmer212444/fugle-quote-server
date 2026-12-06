#!/usr/bin/env python3
"""Research-only Backtrader admission fixture; no historical or broker data."""
import importlib.util
import json
import math
import sys


def main():
    if importlib.util.find_spec('backtrader') is None:
        print(json.dumps({'status':'BLOCKED_ENGINE_NOT_INSTALLED','actual_oos_return':None}))
        return 2
    import backtrader as bt
    import pandas as pd
    if bt.__version__ != '1.9.78.123':
        raise RuntimeError('ENGINE_VERSION_MISMATCH')
    fee, tax, cash = 0.00035625, 0.003, 10000.0
    class TaiwanStockCosts(bt.CommInfoBase):
        params = (('stocklike', True), ('commtype', bt.CommInfoBase.COMM_PERC), ('percabs', True))
        def _getcommission(self, size, price, pseudoexec):
            return abs(size)*price*(fee+(tax if size<0 else 0.0))
    class Fixture(bt.Strategy):
        def __init__(self):
            self.fills=[]
        def next(self):
            if len(self)==1: self.buy(size=10)
            if len(self)==2: self.sell(size=10)
        def notify_order(self, order):
            if order.status==order.Completed:
                self.fills.append((bt.num2date(order.executed.dt).date().isoformat(), order.executed.size, order.executed.price, order.executed.comm))
    data=pd.DataFrame({'open':[89,100,110], 'high':[92,106,112], 'low':[88,99,109], 'close':[90,105,111], 'volume':[10000]*3},index=pd.to_datetime(['2026-01-05','2026-01-06','2026-01-07']))
    engine=bt.Cerebro(stdstats=False)
    engine.adddata(bt.feeds.PandasData(dataname=data))
    engine.addstrategy(Fixture)
    engine.broker.setcash(cash)
    engine.broker.addcommissioninfo(TaiwanStockCosts())
    strategy=engine.run()[0]
    expected=cash+100-1000*fee-1100*(fee+tax)
    assert len(strategy.fills)==2
    assert [f[:3] for f in strategy.fills]==[('2026-01-06',10,100.0),('2026-01-07',-10,110.0)]
    assert math.isclose(strategy.fills[0][3],1000*fee,abs_tol=1e-9)
    assert math.isclose(strategy.fills[1][3],1100*(fee+tax),abs_tol=1e-9)
    assert math.isclose(engine.broker.getcash(),expected,abs_tol=1e-8)
    assert strategy.position.size==0
    print(json.dumps({'status':'SYNTHETIC_EXECUTION_FEE_FIXTURE_PASS','fills':strategy.fills,'expected_cash':expected,'observed_cash':engine.broker.getcash(),'actual_oos_return':None,'remaining':['corporate_actions','limit_lock','liquidity','delisting','PIT']}))
    return 0

if __name__=='__main__':
    sys.exit(main())
