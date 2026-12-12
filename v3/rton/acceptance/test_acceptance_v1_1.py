import pytest
from v3.rton.acceptance.harness_v1_1 import strict_json, check_minimum

@pytest.mark.parametrize('bad', [{1:'x'}, {'x':0.1}, {'x':(1,2)}])
def test_bad_json(bad):
    with pytest.raises(AssertionError): strict_json(bad)

@pytest.mark.parametrize('time,distance,contact', [('1','0',True),('0','1',True),('1','0',False),('3','0',True)])
def test_minimum(time,distance,contact):
    raw={'time':time,'distance_squared':distance,'contact':contact}
    args=([[0,-1,0],[2,1,0]],[[0,0,0],[2,0,0]],0,2,1,raw)
    if time=='1' and distance=='0' and contact: check_minimum(*args)
    else:
        with pytest.raises(AssertionError): check_minimum(*args)

def test_frozen_fail_continuing():
    from types import SimpleNamespace
    from v3.rton.acceptance.run_acceptance_v1_1 import collect
    wrong=lambda *a,**k: {'status':'WRONG'}
    result=collect(SimpleNamespace(check_flight=wrong,check_control=wrong,evaluate_execution=wrong,evaluate_network=wrong))
    assert result['frozen_count']==52
    assert result['additional_count']==34
    assert len(result['rows'])==86
    assert all(row['error'] for row in result['rows'])

@pytest.mark.parametrize('ball,opponent,radius,distance,time',[
 ([[0,0,0],[2,2,0]],[[0,2,1],[2,2,1]],1,'1','2'),
 ([[0,0,0],[2,2,0]],[[0,0,1],[2,0,1]],1,'1','0'),
 ([[0,0,0],[2,2,0]],[[0,1,1],[2,1,1]],1,'1','1'),
 ([[0,0,0],[1,1,0],[2,2,0]],[[0,1,0],[2,1,0]],0,'0','1')])
def test_closed_radius_and_redundant_knots(ball,opponent,radius,distance,time):
    check_minimum(ball,opponent,0,2,radius,{'distance_squared':distance,'time':time,'contact':True})
