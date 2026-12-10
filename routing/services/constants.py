"""Vehicle and search limits for the fuel-route planner."""

MAX_RANGE_MILES = 500.0
MILES_PER_GALLON = 10.0
TANK_GALLONS = MAX_RANGE_MILES / MILES_PER_GALLON
# First search only looks at truck stops close to the highway.
CORRIDOR_MILES = 30.0
# If that band cannot cover the trip, look a little farther off the road.
# This still uses the same driving route. It does not call the map API again.
WIDE_CORRIDOR_MILES = 50.0
USER_AGENT = "fuel-route-assessment/1.0 (local Django project)"
