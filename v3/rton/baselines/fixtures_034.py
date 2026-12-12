"""Exact hand-derived synthetic fixtures, independent of oracle fixture builders."""
def partition_fixture():
    config = dict(horizon=6, contact_radius='1/10', capture_speed_limit=2,
                  min_dwell=1, max_pair_checks=100,
                  roster={'p':'red','q':'red','r':'red','d':'blue'})
    plan = dict(id='partition', initial_holder='p',
                ball_path=[(0,0,0),(1,0,0),(2,2,0),(4,2,0),(5,4,0),(6,4,0)],
                passes=[dict(passer='p',receiver='q',release=1,receive=2),
                        dict(passer='q',receiver='r',release=4,receive=5)])
    players = {actor:[(0,x,0),(6,x,0)] for actor,x in [('p',0),('q',2),('r',4)]}
    worlds = [dict(id=name, complete=True, quality_ok=True,
                   player_paths={**players,'d':path}) for name,path in [
        ('A',[(0,2,-3),(6,2,3)]),
        ('B',[(0,1,'-3/2'),(6,1,'9/2')])]]
    return plan, worlds, config


def one_pass_fixture():
    plan, worlds, config = partition_fixture()
    return ({**plan,'id':'one','passes':plan['passes'][:1],
             'ball_path':[(0,0,0),(1,0,0),(2,2,0),(6,2,0)]},
            {**worlds[0],'id':'clear','player_paths':{
                **worlds[0]['player_paths'],'d':[(0,100,100),(6,100,100)]}},config)
