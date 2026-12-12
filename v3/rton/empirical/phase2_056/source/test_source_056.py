import json
import sqlite3

import pytest

from v3.rton.empirical.phase2_056.source.roster_056 import project
from v3.rton.empirical.phase2_056.source.tracking_056 import Tracking
from v3.rton.empirical.phase2_052.source.index_052 import SCHEMA

KEY = b'a' * 32
DOC = b"""<PutDataRequest><MatchInformation>
<General MatchId="DFL-MAT-J03WMX" HomeTeamId="home_club" GuestTeamId="away_club" Score="OUTCOME"/>
<Environment PitchX="105" PitchY="68"/>
<Teams><Team TeamId="home_club"><Players><Player PersonId="p1" Starting="OUTCOME"/></Players></Team>
<Team TeamId="away_club"><Players><Player PersonId="p2"/></Players></Team>
<Team TeamId="DFL-CLU-REF"/></Teams><Events><Event Result="OUTCOME"/></Events>
</MatchInformation></PutDataRequest>"""


def test_roster_noninterference():
    left = project(DOC, KEY)
    assert left == project(DOC.replace(b'OUTCOME', b'SENTINEL'), KEY)
    encoded = json.dumps(left)
    assert not any(value in encoded for value in ('p1', 'p2', 'home_club', 'away_club', 'OUTCOME'))
    assert left['pitch_m'] == [105, 68]


@pytest.mark.parametrize('payload', [b'<!DOCTYPE x><x/>', DOC.replace(b'DFL-CLU-REF', b'unknown'),
                                    DOC.replace(b'PersonId="p2"', b'PersonId="p1"')])
def test_rejects_unsafe_roster(payload):
    with pytest.raises(ValueError):
        project(payload, KEY)


XML = b"""<PutDataRequest MessageTime="" RequestId="" TransmissionComplete="" TransmissionSuspended="">
<Positions EventTime=""><MetaData MatchId="DFL-MAT-J03WMX" Type="fixture_type">
<PitchSize X="105" Y="68"/></MetaData>
<FrameSet GameSection="firstHalf" MatchId="DFL-MAT-J03WMX" PersonId="p1" TeamId="home_club">
<Frame N="10000" T="2020-01-01T12:00:00Z" X="0" Y="0" A="decorative"/></FrameSet>
<FrameSet GameSection="firstHalf" MatchId="DFL-MAT-J03WMX" PersonId="ball" TeamId="Ball">
<Frame N="10000" T="2020-01-01T12:00:00Z" X="1" Y="0" Z="0" BallStatus="1" BallPossession="OUTCOME"/></FrameSet>
</Positions></PutDataRequest>"""


def rows(xml, roster):
    with sqlite3.connect(':memory:') as db:
        db.executescript(SCHEMA)
        parser = Tracking(db, KEY, roster, b'fixture_type')
        parser.parser.Parse(xml, True)
        return db.execute('SELECT slot,payload FROM samples ORDER BY slot').fetchall()


def test_causal_payload_noninterference():
    assert rows(XML, project(DOC, KEY)) == rows(XML.replace(b'OUTCOME', b'SENTINEL'),
                                               project(DOC.replace(b'OUTCOME', b'SENTINEL'), KEY))
    assert rows(XML, project(DOC, KEY)) == [('ball', b'["1/1","0/1","0/1",true]'),
                                           ('home00', b'["0/1","0/1",null,null]')]


@pytest.mark.parametrize('xml', [XML.replace(b'home_club', b'unknown'),
                                 XML.replace(b'A="decorative"', b'Extra="1"'),
                                 XML.replace(b'fixture_type', b'other')])
def test_tracking_rejects_unknown_role_or_semantics(xml):
    with pytest.raises(ValueError):
        rows(xml, project(DOC, KEY))
