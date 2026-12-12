import pytest
from v3.rton.physics.primitives import check_flight, check_control

def stationary(x, y=0):
    return [(0,x,y),(2,x,y)]

@pytest.mark.parametrize('x,t', [(2,'1/6'),('16.25','65/48')])
def test_exact_witness(x,t):
    r=check_flight([(0,0,0),(2,24,0)], stationary(24), {'d':stationary(x)},0,2,0,12)
    assert r['status']=='INVALID'
    assert r['evidence']['opponents']['d']['time']==t
    assert r['evidence']['opponents']['d']['distance_squared']=='0'

@pytest.mark.parametrize('x,y,radius,status', [(0,0,0,'INVALID'),(24,0,0,'INVALID'),(6,1,1,'INVALID'),('1/2',0,0,'INVALID'),(6,'1.00000000000000000001',1,'VALID')])
def test_closed_contact(x,y,radius,status):
    assert check_flight([(0,0,0),(2,24,0)],stationary(24),{'d':stationary(x,y)},0,2,radius,12)['status']==status

def test_control():
    p=[(0,0,0),(1,1,0),(2,0,0)]
    assert check_control(p,stationary(0),{},0,2,0)['status']=='INVALID'
    assert check_control(p,p,{},0,2,0)['status']=='VALID'
    assert check_control(p,p,{'d':p},0,0,0)['status']=='INVALID'

@pytest.mark.parametrize('limit,status',[(1,'VALID'),('999/1000','INVALID')])
def test_relative_capture(limit,status):
    assert check_flight([(0,0,0),(2,4,0)],[(0,2,0),(2,4,0)],{},0,2,0,limit)['status']==status

@pytest.mark.parametrize('bad',[True,1.0,'nan','inf','1/0',None])
def test_bad_rational(bad):
    with pytest.raises(ValueError):
        check_control(stationary(0),stationary(0),{},0,2,bad)

def test_bad_paths():
    for p in [[],[(0,0,0)],[(0,0,0),(0,1,0)],[(0,0),(2,0,0)]]:
        with pytest.raises(ValueError):
            check_control(p,stationary(0),{},0,2,0)

def test_flight_law():
    for p in [stationary(0),[(0,0,0),(1,3,0),(2,4,0)]]:
        assert check_flight(p,stationary(4),{},0,2,0,10)['status']=='INVALID'
    assert check_flight([(0,0,0),(1,2,0),(2,4,0)],stationary(4),{},0,2,0,2)['status']=='VALID'

def test_missing_and_comoving():
    assert check_control(stationary(0),[(1,0,0),(2,0,0)],{},0,2,0)['status']=='UNKNOWN'
    assert check_control(stationary(0),stationary(0),{'d':stationary(1)},0,2,0)['status']=='VALID'
    assert check_flight([(0,0,0),(2,4,0)],stationary(3),{},0,2,0,9)['status']=='INVALID'

def test_earlier_arrival_not_occupancy():
    assert check_flight([(0,0,0),(2,4,0)],stationary(4),{'d':[(0,2,0),(2,2,4)]},0,2,0,2)['status']=='VALID'
