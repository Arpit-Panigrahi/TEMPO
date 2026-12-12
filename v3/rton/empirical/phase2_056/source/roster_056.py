"""Project only the static V2 match-information fields used by the join."""
import hashlib
import hmac
import re

from defusedxml import ElementTree as XML
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError

from ...phase2_051.source.positions_051 import MATCH, measure

OFFICIALS = frozenset({'DFL-CLU-REF', 'REFEREE', 'Referee'})


def token(key, kind, value):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,96}', value):
        raise ValueError('INVALID_STATIC_ID')
    return hmac.digest(key, (kind + ':' + value).encode('ascii'), hashlib.sha256).hex()


def one(node, tag):
    found = node.findall(tag)
    if len(found) != 1:
        raise ValueError('STATIC_CARDINALITY')
    return found[0]


def project(payload, key):
    try:
        root = XML.fromstring(payload, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ParseError) as exc:
        raise ValueError('UNSAFE_STATIC_XML') from exc
    if root.tag not in ('PutDataRequest', 'MatchInformation'):
        raise ValueError('STATIC_ENVELOPE')
    info = root if root.tag == 'MatchInformation' else one(root, 'MatchInformation')
    general, pitch = one(info, 'General'), one(info, 'Environment')
    if (general.get('MatchId') or general.get('Id')) != MATCH:
        raise ValueError('STATIC_MATCH')
    if tuple(measure(pitch.get('Pitch' + axis)) for axis in 'XY') != ('105/1', '68/1'):
        raise ValueError('STATIC_PITCH')
    home = (general.get('HomeTeamId') or '').strip()
    away = (general.get('AwayTeamId') or general.get('GuestTeamId') or '').strip()
    if not home or not away or home == away or {home, away} & OFFICIALS:
        raise ValueError('STATIC_COMPETING_TEAMS')
    teams = {home: 'home', away: 'away'}
    roster, exclusions, seen = {}, [], set()
    counts = {'home': 0, 'away': 0}
    for team in one(info, 'Teams').findall('Team'):
        ident = (team.get('TeamId') or '').strip()
        if ident in seen:
            raise ValueError('STATIC_DUPLICATE_TEAM')
        seen.add(ident)
        team_key = token(key, 'team', ident)
        if ident in OFFICIALS:
            exclusions.append(team_key)
            continue
        if ident not in teams:
            raise ValueError('STATIC_UNKNOWN_ROLE')
        role = teams[ident]
        nodes = one(team, 'Players').findall('Player')
        if not 0 < len(nodes) <= 64:
            raise ValueError('STATIC_PLAYER_COUNT')
        identifiers = sorted((player.get('PersonId') or '').strip() for player in nodes)
        for ordinal, player_id in enumerate(identifiers):
            player_key = token(key, 'person', player_id)
            if player_key in roster:
                raise ValueError('STATIC_DUPLICATE_PLAYER')
            roster[player_key] = [team_key, f'{role}{ordinal:02}']
        counts[role] = len(nodes)
    if not all(counts.values()):
        raise ValueError('STATIC_COMPETING_TEAMS')
    return {'players': roster, 'official_teams': sorted(exclusions), 'counts': counts,
            'pitch_m': [105, 68], 'ball_rule': 'case-insensitive TeamId ball'}

