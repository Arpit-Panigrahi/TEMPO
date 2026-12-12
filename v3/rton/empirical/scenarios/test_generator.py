from fractions import Fraction as F
import pytest
from v3.rton.empirical.scenarios.generator import rational, quantize, generate

@pytest.mark.parametrize('s', ['1', '0.1', '+1/2', '01/2', '1/0', '٢/3', 0.5, True, '2/4'])
def test_strict(s):
    with pytest.raises(ValueError):
        rational(s)

@pytest.mark.parametrize('x,y', [('1/200',0), ('3/200',F(1,50)), ('-1/200',0), ('-3/200',F(-1,50))])
def test_ties(x,y):
    assert quantize(F(x)) == y

def test_real_blocked():
    assert generate({'source_kind':'idsse'})['status'] == 'BLOCKED_EVALUATION'
