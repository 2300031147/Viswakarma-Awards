import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from separation import check_corridors

# Local metric coordinates converted consistently for the geometry check.
def ll(x,y):return [80+x/106700,16+y/111320]

def setup(a,b,homes=((0,0),(0,100)),heights=(10,30)):
    plan={'assignments':[{'drone_id':key,'altitude_m':h,'route':[{'coordinate':ll(*p)} for p in route]} for key,route,h in zip(['a','b'],[a,b],heights)]}
    states={key:{'altitude_m':0,'navigation':{'lon':ll(*p)[0],'lat':ll(*p)[1],'altitude_msl_m':100}} for key,p in zip(['a','b'],homes)}
    return plan,states

def test_crossing_routes_rejected_even_with_large_height_difference():
    p,s=setup([(100,100)],[(100,0)])
    with pytest.raises(ValueError,match='intersect'):check_corridors(p,s)

def test_shared_endpoint_rejected_even_when_arrival_times_differ():
    p,s=setup([(100,0)],[(100,0)])
    with pytest.raises(ValueError,match='intersect'):check_corridors(p,s)

def test_early_rtl_crossing_is_rejected_without_normal_search_leg_crossing():
    # A searches around the left/top sides. Its early RTL diagonal would cross
    # B's otherwise disjoint vertical search route.
    p,s=setup([(0,100),(100,100)],[(60,80)],homes=((0,0),(60,40)))
    with pytest.raises(ValueError,match='RTL corridor envelopes intersect'):check_corridors(p,s)

def test_disjoint_routes_still_require_horizontal_margin_at_five_foot_layers():
    p,s=setup([(100,0)],[(100,30)],homes=((0,0),(0,30)),heights=(6,7.524))
    check_corridors(p,s)
    p,s=setup([(100,0)],[(100,1)],homes=((0,0),(0,1)),heights=(6,7.524))
    with pytest.raises(ValueError,match='5 ft'):check_corridors(p,s)

def test_separate_corridors_at_different_heights_are_accepted():
    p,s=setup([(0,100),(40,100)],[(100,100)],homes=((0,0),(100,0)))
    check_corridors(p,s)

def test_moving_aircraft_after_upload_is_rechecked_before_launch_dispatch():
    import threading,time
    from types import SimpleNamespace
    from unittest.mock import Mock
    from hardware_flight import HardwareFlight
    from shared.flight_protocol import digest
    p,s=setup([(0,100)],[(100,100)],homes=((0,0),(100,0)))
    check_corridors(p,s)
    p.update(id='m',environment='monitor',end_action='RTL',speed_mps=2,stagger_s=5)
    h=HardwareFlight.__new__(HardwareFlight)
    h.control=SimpleNamespace(lock=threading.RLock(),missions={'m':p})
    h.lock=threading.RLock();h.phase='prepared';h.mission_id='m';h.prepared={};h.states=s;h.begin=Mock()
    for a in p['assignments']:
        value=digest({**a,'speed_mps':2,'end_action':'RTL'})
        h.prepared[a['drone_id']]=value
        s[a['drone_id']].update(ready=True,received_at=time.time(),plan_hash=value)
    # Move A to B's launch point after a hypothetical successful upload.
    s['a']['navigation'].update(lon=ll(100,0)[0],lat=ll(100,0)[1])
    with pytest.raises(ValueError,match='intersect'):h.launch('m','LAUNCH m')
    h.begin.assert_not_called()


@pytest.mark.parametrize('heights',[(6,7.524),(10,30),(5,60)])
def test_nearby_corridors_have_no_height_exemption(heights):
    p,s=setup([(100,0)],[(100,1)],homes=((0,0),(0,1)),heights=heights)
    with pytest.raises(ValueError,match='5 ft horizontally'):check_corridors(p,s)


def test_runtime_overflight_risk_is_flagged_even_with_wide_vertical_gap():
    from separation import conflicts
    def state(x,height):
        return {'armed':True,'received_at':100,'navigation':{'valid':True,'lat':16,'lon':ll(x,0)[0],'altitude_msl_m':height,'vn_mps':0,'ve_mps':0,'vu_mps':0}}
    states={'upper':state(0,60),'lower':state(0,5)}
    alert=conflicts(states,now=100)
    assert alert and alert[0]['vertical_m']==55 and alert[0]['clearance_validated'] is False
    states['lower']=state(30,5)
    assert not conflicts(states,now=100)
    states['lower']=state(0,5);states['lower']['navigation']['valid']=False
    assert not conflicts(states,now=100)


def test_user_selected_five_foot_margin_accepts_six_feet_and_rejects_four():
    from separation import HORIZONTAL_SEPARATION_M,check_layers
    assert HORIZONTAL_SEPARATION_M==1.524
    p,s=setup([(100,0)],[(100,6*.3048)],homes=((0,0),(0,6*.3048)))
    p['stagger_s']=5
    assert check_layers(p)['horizontal_m']==1.524
    check_corridors(p,s)
    p,s=setup([(100,0)],[(100,4*.3048)],homes=((0,0),(0,4*.3048)))
    with pytest.raises(ValueError,match='5 ft horizontally'):check_corridors(p,s)


def test_runtime_five_foot_minimum_has_same_boundary_as_planning():
    from separation import conflicts
    def v(y):return {'armed':True,'received_at':100,'navigation':{'valid':True,'lat':16+y/111320,'lon':80.,'altitude_msl_m':20.,'vn_mps':0.,'ve_mps':0.,'vu_mps':0.}}
    assert conflicts({'a':v(0),'b':v(4*.3048)},now=100)
    assert not conflicts({'a':v(0),'b':v(6*.3048)},now=100)


def test_launch_aware_fallback_repairs_equal_strips_without_losing_cells():
    from planner import plan_mission
    # A middle aircraft's balanced sweep comes within 5 ft of the right launch.
    boundary=[ll(0,0),ll(29.3,0),ll(29.3,25.3),ll(0,25.3)]
    homes={'left':ll(2.66,17.18),'middle':ll(10.85,12.2),'right':ll(20.78,8.1)}
    data={'boundary':boundary,'drone_ids':list(homes),'spacing_m':5.5635588144,'altitude_m':3,'_launch_coordinates':homes}
    states={key:{'navigation':{'lon':p[0],'lat':p[1]}} for key,p in homes.items()}
    baseline=plan_mission(data,list(homes))
    with pytest.raises(ValueError):check_corridors(baseline,states)
    revised=plan_mission({**data,'_enforce_corridor_spacing':True},list(homes))
    check_corridors(revised,states)
    assert revised['allocation_strategy']=='launch-proximity'
    assert len(revised['cells'])==len(baseline['cells'])
    assert sum(a['cell_count'] for a in revised['assignments'])==len(revised['cells'])
    assert all(a['cell_count']>0 for a in revised['assignments'])


def test_launch_aware_fallback_does_not_accept_collocated_homes():
    from planner import plan_mission
    homes={'a':ll(0,0),'b':ll(0,0)}
    with pytest.raises(ValueError,match='Cannot divide'):
        plan_mission({'boundary':[ll(0,0),ll(30,0),ll(30,30),ll(0,30)],'drone_ids':list(homes),'spacing_m':5,'_launch_coordinates':homes,'_enforce_corridor_spacing':True},list(homes))


def test_rectangular_grid_sweeps_are_axis_aligned_and_repeatable():
    from planner import plan_mission
    data={'boundary':[ll(0,0),ll(33,0),ll(33,27),ll(0,27)],'drone_ids':['a','b','c'],'spacing_m':5}
    p=plan_mission(data,['a','b','c']);again=plan_mission(data,['a','b','c'])
    assert p==again and p['route_pattern']=='parallel-grid-sweep'
    assert len({a['first_heading'] for a in p['assignments']})==1
    for a in p['assignments']:
        assert len([w for w in a['route'] if w['cell_id']])==a['cell_count']
        for x,y in zip(a['route'],a['route'][1:]):
            assert abs(x['coordinate'][0]-y['coordinate'][0])<1e-10 or abs(x['coordinate'][1]-y['coordinate'][1])<1e-10


def test_automatic_density_provides_strips_for_long_narrow_area():
    from planner import plan_mission
    data={'boundary':[ll(0,0),ll(4,0),ll(4,120),ll(0,120)],'drone_ids':['a','b','c'],'auto_grid':True,'_launch_coordinates':{'a':ll(.5,0),'b':ll(2,0),'c':ll(3.5,0)}}
    p=plan_mission(data,['a','b','c'])
    assert p['grid_layout']['columns']>=3
    assert all(a['cell_count']>0 for a in p['assignments'])
