import pandas as pd
from engine.strategy import add_indicators, generate_signal
from engine.risk import RiskSettings


def test_indicators_are_created():
    df=pd.DataFrame({'time':range(100),'open':[1+i*.001 for i in range(100)],'high':[1.01+i*.001 for i in range(100)],'low':[.99+i*.001 for i in range(100)],'close':[1+i*.001 for i in range(100)]})
    out=add_indicators(df)
    assert {'ema_fast','ema_slow','rsi','atr'}.issubset(out.columns)
    assert generate_signal(out.iloc[-1]) in {'BUY','SELL','FLAT'}


def test_risk_rejects_over_one_percent():
    try:
        RiskSettings(risk_per_trade_pct=1.5).validate()
        assert False, 'should reject risk above 1%'
    except ValueError:
        assert True
