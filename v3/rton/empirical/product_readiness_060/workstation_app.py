"""Opt-in ASGI successor for the pinned TEMPO workstation backend."""

from copy import copy

from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse, Response

from app import server
from tempo.data.episode_catalog import EpisodeCatalog


async def episode_response(episode_id: str):
    data = await server.get_episode(episode_id)
    if type(server.catalog) is not EpisodeCatalog or episode_id in server._narration_store:
        return data
    try:
        response = JSONResponse(data)
    except (TypeError, ValueError):
        return data
    # FastAPI's encoder filters SQLAlchemy-private keys. Defer any possible
    # match to it, even if the prefix happens to occur in a string value.
    if b'"_sa' in response.body:
        return data
    return response


async def sportscode_response(episode_id: str, scenario_id: str | None = None):
    response = await server.export_sportscode_xml(episode_id, scenario_id)
    if scenario_id is None:
        return response
    horizon_frames = server.catalog.get_scenario(scenario_id).horizon_frames
    label = (
        "      <label>\n"
        "        <group>Scenario Horizon</group>\n"
        f"        <text>{horizon_frames} frames</text>\n"
        "      </label>\n"
    ).encode("ascii")
    closing = b"    </instance>"
    assert response.body.count(closing) == 1, "Unexpected Sportscode instance layout"
    headers = {name: value for name, value in response.headers.items() if name != "content-length"}
    return Response(response.body.replace(closing, label + closing, 1), headers=headers)


def create_app():
    """Retain the original stack while replacing only these two GET handlers."""
    replacements = {
        server.get_episode: episode_response,
        server.export_sportscode_xml: sportscode_response,
    }
    app = copy(server.app)
    app.router = copy(server.app.router)
    app.router.middleware_stack = app.router.app
    app.router.routes = [
        APIRoute(
            route.path,
            replacements[route.endpoint],
            methods=route.methods,
            name=route.name,
            response_model=None,
        )
        if isinstance(route, APIRoute) and route.endpoint in replacements
        else route
        for route in server.app.routes
    ]
    app.middleware_stack = None
    return app
