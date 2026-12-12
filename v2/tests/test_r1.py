"""Adversarial synthetic regressions for independent validator integrity."""
from dataclasses import replace
from types import SimpleNamespace
import numpy as np
import pytest
from v2.tests.test_metrica import fixture
from v2.data.providers.metrica import load_match
from v2.data.validate import parity, event_parity


def stub(m, **changes):
    return SimpleNamespace(**(vars(m) | changes))


def test_nan_cannot_pass_oracle(tmp_path):
    m = load_match(fixture(tmp_path))
    a = m.xy.copy(); a[0, 0] = np.nan
    assert parity(stub(m, xy=a), tmp_path)[2]


def test_wrong_event_index_cannot_pass(tmp_path):
    m = load_match(fixture(tmp_path))
    bad = replace(m.events[0], start=replace(m.events[0].start, index=3))
    assert event_parity(stub(m, events=(bad,)), tmp_path)['failures']


@pytest.mark.parametrize('value',[np.nan,np.inf,-np.inf])
@pytest.mark.parametrize('field',['xy','velocity'])
def test_constructor_and_oracle_nonfinite(tmp_path,value,field):
    m = load_match(fixture(tmp_path))
    a = getattr(m,field).copy(); a[1,0] = value
    with pytest.raises(ValueError): replace(m,**{field:a})
    assert parity(stub(m,**{field:a}),tmp_path)[2]


@pytest.mark.parametrize('case',['mask','shape','key','finite','invalid_filled','clock','roster','membership','dtype'])
def test_malformed_columns(tmp_path,case):
    m = load_match(fixture(tmp_path)); changes = {}
    if case == 'mask':
        a=m.valid.copy(); a[0,0]=False; changes['valid']=a
    elif case == 'shape': changes['xy']=m.xy[:-1]
    elif case == 'key': changes['keys']=((1,99),)+m.keys[1:]
    elif case == 'finite':
        a=m.xy.copy(); a[0,0,0]+=1; changes['xy']=a
    elif case == 'invalid_filled':
        a=m.xy.copy(); a[2]=0; changes['xy']=a
    elif case == 'clock':
        a=m.timestamps.copy(); a[0]=np.nan; changes['timestamps']=a
    elif case == 'roster': changes['players']=m.players[:-1]
    elif case == 'membership': changes['on_pitch']=np.ones_like(m.on_pitch)
    else: changes['valid']=m.valid.astype(int)
    assert parity(stub(m,**changes),tmp_path)[2]
    if case != 'finite':
        with pytest.raises(ValueError): replace(m,**changes)


@pytest.mark.parametrize('changes',[{'index':3},{'period':2},{'source_frame_id':2},{'source_timestamp_s':.08},{'status':'missing_frame'},{'time_delta_s':.01}])
def test_anchor_corruption_all_fields(tmp_path,changes):
    m=load_match(fixture(tmp_path))
    event=replace(m.events[0],start=replace(m.events[0].start,**changes))
    assert event_parity(stub(m,events=(event,)),tmp_path)['failures']
    with pytest.raises(ValueError): replace(m,events=(event,))


def test_events_swapped_missing_and_semantics(tmp_path):
    rows=[['Home','PASS','',1,1,.04,2,.09,'Player7','','','','',''],
          ['Away','SET PIECE','',1,1,.04,0,0,'Player7','','','','',''],
          ['Home','PASS','',1,3,.13,2,.09,'Player7','','','','',''],
          ['Home','PASS','',1,-2,-.1,2,.09,'Player7','','','','','']]
    m=load_match(fixture(tmp_path,events=rows))
    assert not event_parity(m,tmp_path)['failures']
    assert [e.semantic_status for e in m.events] == ['valid','unresolved','invalid_source','invalid_source']
    assert m.events[1].end.index is None and m.events[1].end.status == 'missing_frame'
    assert event_parity(stub(m,events=tuple(reversed(m.events))),tmp_path)['failures']
    e=replace(m.events[1],end=replace(m.events[1].end,index=0))
    assert event_parity(stub(m,events=(m.events[0],e)+m.events[2:]),tmp_path)['failures']


def test_provider_neutral_and_owned_arrays(tmp_path):
    m=load_match(fixture(tmp_path)); xy=m.xy.copy()
    players=tuple(replace(p,team_id='red' if p.team_id=='home' else 'blue') for p in m.players)
    prov=dict(m.provenance); prov['nested']={'items':[1,2]}
    neutral=replace(m,provider='synthetic_provider',players=players,xy=xy,provenance=prov)
    xy[0]=0; prov['nested']['items'].append(3)
    assert neutral.frame(0)['ball']['source']=='synthetic_provider'
    assert set(neutral.frame(0)['attacking_direction'])=={'red','blue'}
    assert neutral.provenance['nested']['items']==(1,2)
    assert neutral.xy[0,0,0] != 0
    with pytest.raises(ValueError): neutral.xy.setflags(write=True)
    import json
    json.dumps(neutral.frame(2),allow_nan=False)
    assert all(p['on_pitch'] is None for p in neutral.frame(0)['players'].values())


def test_constructor_dimensions_keys_directions(tmp_path):
    m=load_match(fixture(tmp_path))
    for kwargs in [{'pitch_length_m':-1},{'keys':(m.keys[0],)*4},{'players':(m.players[0],)*2},
                   {'directions':{(1,'home'):'left_to_right'}}]:
        with pytest.raises(ValueError): replace(m,**kwargs)


def test_cli_integrity_failure_nonzero(tmp_path,monkeypatch):
    import sys,json
    import v2.data.validate as validator
    path=fixture(tmp_path/'source'); m=load_match(path)
    a=m.xy.copy(); a[0,0]=np.nan
    monkeypatch.setattr(validator,'load_match',lambda _:stub(m,xy=a))
    monkeypatch.setattr(sys,'argv',['validate','--data',str(path),'--output',str(tmp_path/'bad.json')])
    assert validator.main()==1
    assert json.loads((tmp_path/'bad.json').read_text())['status']=='FAIL'


def test_kinematics_masks_reset_and_direction():
    from v2.features.kinematics import backward_velocity
    from v2.contracts.tracking import transform_velocity
    t=np.array([.04,.09,.13,.17,.6,.64,.04,.08])
    p=np.array([1,1,1,1,1,1,2,2]); xy=np.stack([t*2,t*3],axis=1)[:,None,:]
    mask=np.ones((8,1),bool); mask[2]=False; xy[2]=np.nan
    v,vm=backward_velocity(xy,mask,p,t)
    assert vm[:,0].tolist()==[False,True,False,False,False,True,False,True]
    np.testing.assert_allclose(v[1,0],[2,3])
    np.testing.assert_allclose(transform_velocity(transform_velocity(v,'right_to_left'),'right_to_left'),v,equal_nan=True)
    changed=xy.copy(); changed[5:]=999; changed_mask=mask.copy(); changed_mask[5:]=False
    other,other_mask=backward_velocity(changed,changed_mask,p,t)
    np.testing.assert_array_equal(v[:5],other[:5]); np.testing.assert_array_equal(vm[:5],other_mask[:5])
