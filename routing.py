from math import hypot

from models import Station, Category, MapElement


def match_count(station, interest_ids):
    return len([c for c in station.categories if c.id in interest_ids])


def relevant_stations(interest_ids):
    if not interest_ids:
        return []
    return (
        Station.query
        .filter(
            Station.is_active == True,
            Station.categories.any(Category.id.in_(interest_ids))
        )
        .all()
    )


def room_center(station):
    element = (
        MapElement.query
        .filter(MapElement.station_id == station.id, MapElement.kind.in_(['room', 'marker']))
        .first()
    )
    if not element:
        return None
    if element.kind == 'room':
        return element.floor_id, element.x + element.width / 2, element.y + element.height / 2
    return element.floor_id, element.x, element.y


def distance(a, b):
    if a is None or b is None or a[0] != b[0]:
        return float('inf')
    return hypot(a[1] - b[1], a[2] - b[2])


def sort_floor(stations, centers, start):
    pending = sorted(stations, key=lambda s: (s.order or 0, s.room_number or ''))
    result = []
    position = start
    while pending:
        chosen = min(pending, key=lambda s: distance(position, centers.get(s.id)))
        pending.remove(chosen)
        result.append(chosen)
        position = centers.get(chosen.id) or position
    return result


def build_route(interest_ids, current_station=None):
    stations = relevant_stations(interest_ids)
    if not stations:
        return []

    centers = {s.id: room_center(s) for s in stations}
    if current_station:
        start_level = current_station.floor or 0
        start_point = room_center(current_station)
    else:
        start_level = min(s.floor or 0 for s in stations)
        start_point = None

    levels = sorted({s.floor or 0 for s in stations}, key=lambda l: (abs(l - start_level), l))
    route = []
    for level in levels:
        group = [s for s in stations if (s.floor or 0) == level]
        start = start_point if level == start_level else None
        route.extend(sort_floor(group, centers, start))
    return route