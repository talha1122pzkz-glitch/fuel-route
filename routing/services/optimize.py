"""Choose where to buy fuel so the trip costs as little as possible.

The vehicle starts with a full tank. Fuel already in the tank is not charged again.
Gallons bought along the way are the money that counts.

Stops lie on one road, in mile order. For a chosen next stop the best purchase is:

- Fill the tank when the next stop is more expensive. Cheap fuel should occupy the tank.
- Otherwise buy only enough to reach that next stop. There is no reason to carry
  expensive fuel into a cheaper station.
- On the hop to the destination, buy only enough to arrive. Leftover fuel would be
  money spent for miles that are not driven.

Any stop sequence is allowed as long as each hop is within the tank range. Because
every hop moves forward, one left-to-right pass finds the minimum cost.
"""

from routing.services.constants import MAX_RANGE_MILES, MILES_PER_GALLON


class _Point:
    __slots__ = ("mile", "price", "candidate")

    def __init__(self, mile, price, candidate):
        self.mile = mile
        self.price = price
        self.candidate = candidate


class _Node:
    __slots__ = ("cost", "fuel", "prev_i", "prev_key", "gallons", "reason")

    def __init__(self, cost, fuel, prev_i, prev_key, gallons, reason):
        self.cost = cost
        self.fuel = fuel
        self.prev_i = prev_i
        self.prev_key = prev_key
        self.gallons = gallons
        self.reason = reason


def plan_fuel_stops(
    candidates,
    total_miles,
    max_range_miles: float = MAX_RANGE_MILES,
    mpg: float = MILES_PER_GALLON,
):
    total_miles = float(total_miles)
    start_fuel = float(max_range_miles)
    ordered = sorted(
        (item for item in candidates if item.price and item.price > 0),
        key=lambda item: (item.mile, item.price),
    )
    points = [_Point(0.0, None, None)]
    for item in ordered:
        if 0 < item.mile < total_miles:
            points.append(_Point(float(item.mile), float(item.price), item))
    points.append(_Point(total_miles, None, None))

    if total_miles <= start_fuel + 1e-6:
        return _success([], 0.0, start_fuel - total_miles)

    states = [dict() for _ in points]
    start_key = _fuel_key(start_fuel)
    states[0][start_key] = _Node(0.0, start_fuel, None, None, 0.0, "")
    last = len(points) - 1

    for index in range(last):
        states[index] = _prune(states[index])
        for fuel_key, node in states[index].items():
            for nxt in range(index + 1, last + 1):
                distance = points[nxt].mile - points[index].mile
                if distance > max_range_miles + 1e-6:
                    break
                if distance <= 1e-6:
                    continue
                decision = _purchase(
                    fuel=node.fuel,
                    distance=distance,
                    price_here=points[index].price,
                    price_next=points[nxt].price,
                    is_destination=(nxt == last),
                    max_range_miles=max_range_miles,
                    mpg=mpg,
                )
                if decision is None:
                    continue
                added_cost, gallons, arrive, reason = decision
                _relax(
                    states[nxt],
                    arrive=arrive,
                    cost=node.cost + added_cost,
                    prev_i=index,
                    prev_key=fuel_key,
                    gallons=gallons,
                    reason=reason,
                    max_range_miles=max_range_miles,
                )

    if not states[last]:
        return {
            "feasible": False,
            "stops": [],
            "total_cost": None,
            "fuel_left_miles": None,
            "gallons_purchased": 0.0,
            "message": _gap_message(points, total_miles, max_range_miles, start_fuel),
        }

    best_key, best = min(states[last].items(), key=lambda item: (item[1].cost, -item[1].fuel))
    stops = _rebuild(states, points, last, best_key)
    fuel_left = _check_simulation(stops, total_miles, start_fuel, max_range_miles, mpg)
    return {
        "feasible": True,
        "stops": stops,
        "total_cost": best.cost,
        "fuel_left_miles": max(0.0, fuel_left),
        "gallons_purchased": sum(stop["gallons"] for stop in stops),
        "message": "",
    }


def _purchase(fuel, distance, price_here, price_next, is_destination, max_range_miles, mpg):
    """Return (added_cost, gallons, arrive_fuel, reason) or None when the hop is impossible."""
    if price_here is None:
        if distance > fuel + 1e-6:
            return None
        return 0.0, 0.0, fuel - distance, ""

    if is_destination or price_here >= price_next:
        buy_miles = max(0.0, distance - fuel)
        if fuel + buy_miles > max_range_miles + 1e-4:
            return None
        arrive = fuel + buy_miles - distance
        gallons = buy_miles / mpg
        if is_destination:
            reason = "Bought enough fuel to reach the destination."
        else:
            reason = "Bought only enough to reach a cheaper or same-priced stop."
        return gallons * price_here, gallons, max(0.0, arrive), reason

    buy_miles = max(0.0, max_range_miles - fuel)
    arrive = max_range_miles - distance
    if arrive < -1e-6:
        return None
    gallons = buy_miles / mpg
    reason = "Filled the tank because the next fuel stop costs more."
    return gallons * price_here, gallons, arrive, reason


def _relax(bucket, arrive, cost, prev_i, prev_key, gallons, reason, max_range_miles):
    arrive = min(max_range_miles, max(0.0, arrive))
    key = _fuel_key(arrive)
    current = bucket.get(key)
    if current is None or cost < current.cost - 1e-9 or (
        abs(cost - current.cost) <= 1e-9 and arrive > current.fuel
    ):
        bucket[key] = _Node(cost, arrive, prev_i, prev_key, gallons, reason)


def _prune(bucket):
    """Drop a state when another state at this stop has at least as much fuel and a lower cost."""
    best_cost = float("inf")
    kept = {}
    for fuel_key, node in sorted(bucket.items(), key=lambda item: -item[0]):
        if node.cost < best_cost - 1e-9:
            kept[fuel_key] = node
            best_cost = node.cost
    return kept


def _rebuild(states, points, index, fuel_key):
    purchases = []
    while index is not None:
        node = states[index][fuel_key]
        if node.prev_i is None:
            break
        if node.gallons > 0.001:
            station_point = points[node.prev_i]
            purchases.append(
                {
                    "candidate": station_point.candidate,
                    "mile": station_point.mile,
                    "price": station_point.price,
                    "gallons": node.gallons,
                    "cost": node.gallons * station_point.price,
                    "reason": node.reason,
                    "fuel_after_miles": 0.0,
                }
            )
        index, fuel_key = node.prev_i, node.prev_key
    purchases.reverse()
    return purchases


def _check_simulation(stops, total_miles, start_fuel, max_range_miles, mpg):
    fuel = start_fuel
    position = 0.0
    for stop in stops:
        fuel -= stop["mile"] - position
        if fuel < -0.05:
            raise RuntimeError("Fuel plan runs dry before a stop.")
        fuel += stop["gallons"] * mpg
        if fuel > max_range_miles + 0.05:
            raise RuntimeError("Fuel plan overfills the tank.")
        stop["fuel_after_miles"] = fuel
        position = stop["mile"]
    fuel -= total_miles - position
    if fuel < -0.05:
        raise RuntimeError("Fuel plan runs dry before the destination.")
    purchased_miles = sum(stop["gallons"] for stop in stops) * mpg
    if abs((start_fuel - fuel) + purchased_miles - total_miles) > 0.05:
        raise RuntimeError("Fuel purchased does not match miles driven.")
    return fuel


def _success(stops, total_cost, fuel_left):
    return {
        "feasible": True,
        "stops": stops,
        "total_cost": total_cost,
        "fuel_left_miles": max(0.0, fuel_left),
        "gallons_purchased": sum(stop["gallons"] for stop in stops),
        "message": "",
    }


def _gap_message(points, total_miles, max_range_miles, start_fuel):
    reachable = start_fuel
    anchor = 0.0
    for point in points[1:-1]:
        if point.mile <= reachable + 1e-6:
            reachable = max(reachable, point.mile + max_range_miles)
            anchor = point.mile
        else:
            gap = point.mile - anchor
            return (
                f"No truck stop near the route can bridge the gap around mile {anchor:.0f}. "
                f"The next stop is {gap:.0f} miles away and a full tank lasts {max_range_miles:.0f} miles."
            )
    if total_miles > reachable + 1e-6:
        return (
            f"The destination is {total_miles - anchor:.0f} miles past the last reachable truck stop "
            f"near mile {anchor:.0f}. A full tank lasts {max_range_miles:.0f} miles."
        )
    return "No fuel plan can finish this trip within the tank range."


def _fuel_key(fuel_miles: float) -> int:
    return int(round(fuel_miles * 10))
