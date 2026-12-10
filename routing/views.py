import json
import time

from django import get_version
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from routing.services.locations import LocationError
from routing.services.osrm import RoutingError
from routing.services.planner import plan_route
from routing.services.stations import station_stats


@require_GET
def home(request):
    return render(request, "routing/home.html")


@require_GET
def health(request):
    stats = station_stats()
    return JsonResponse(
        {
            "status": "ok",
            "django": get_version(),
            "stations": stats["count"],
            "stations_geocoded": stats["geocoded"],
            "stations_city_center": stats["city_center"],
            "routing_provider": "OSRM",
        }
    )


@csrf_exempt
@require_http_methods(["GET", "POST"])
def route_api(request):
    started = time.perf_counter()
    try:
        start, finish = _inputs(request)
        payload = plan_route(start, finish)
    except LocationError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except RoutingError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    except json.JSONDecodeError:
        return JsonResponse({"error": "The request body is not valid JSON."}, status=400)

    cache.set(f"map:{payload['map_id']}", payload, 3600)
    payload["map_url"] = request.build_absolute_uri(f"/map/{payload['map_id']}/")
    payload["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
    return JsonResponse(payload)


@require_GET
def map_page(request, map_id):
    payload = cache.get(f"map:{map_id}")
    if payload is None:
        return render(request, "routing/missing.html", status=404)
    return render(request, "routing/home.html", {"initial_json": payload})


def _inputs(request):
    if request.method == "GET":
        start = request.GET.get("start", "")
        finish = request.GET.get("finish", "")
    elif request.content_type and "json" in request.content_type:
        body = json.loads(request.body.decode() or "{}")
        start = body.get("start", "")
        finish = body.get("finish", "")
    else:
        start = request.POST.get("start", "")
        finish = request.POST.get("finish", "")
    if not str(start).strip() or not str(finish).strip():
        raise LocationError("Provide both 'start' and 'finish'. Example: Chicago, IL to Denver, CO.")
    return str(start), str(finish)
