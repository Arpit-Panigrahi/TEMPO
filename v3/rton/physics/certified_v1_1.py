"""Strict versioned admission around unchanged exact physics algorithms."""
from . import primitives as legacy
from . import exact_v1_1 as exact


def _paths(ball, other, opponents):
    from collections.abc import Mapping
    if not isinstance(opponents,Mapping):
        raise ValueError('opponent mapping required')
    return exact.path(ball),exact.path(other),{k:exact.path(p) for k,p in opponents.items()}


def check_flight(ball_path, receiver_path, opponent_paths, release, receive, contact_radius, capture_speed_limit):
    ball,receiver,opponents=_paths(ball_path,receiver_path,opponent_paths)
    values=tuple(exact.rational(x) for x in (release,receive,contact_radius,capture_speed_limit))
    return legacy.check_flight(ball,receiver,opponents,*values)


def check_control(ball_path, holder_path, opponent_paths, start, end, contact_radius):
    ball,holder,opponents=_paths(ball_path,holder_path,opponent_paths)
    values=tuple(exact.rational(x) for x in (start,end,contact_radius))
    return legacy.check_control(ball,holder,opponents,*values)
