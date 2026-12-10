import json
import unittest
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, SimpleTestCase

from routing.services.geo import haversine_miles
from routing.services.locations import LocationError, locate
from routing.services.stations import Station, StationIndex


class LocationTests(SimpleTestCase):
    def test_chicago_is_in_illinois(self):
        found = locate("Chicago, IL")
        self.assertEqual(found.label, "Chicago, IL")
        self.assertAlmostEqual(found.latitude, 41.88, delta=0.2)
        self.assertEqual(found.network_calls, 0)

    def test_state_name_and_saint_abbreviation(self):
        found = locate("St. Louis, Missouri")
        self.assertTrue(found.label.endswith(", MO"))
        self.assertIn("Louis", found.label)

    def test_ambiguous_city_asks_for_a_state(self):
        with self.assertRaises(LocationError) as caught:
            locate("Springfield")
        self.assertIn("more than one state", str(caught.exception))

    def test_canada_is_rejected(self):
        with self.assertRaises(LocationError) as caught:
            locate("Toronto, ON")
        self.assertIn("United States", str(caught.exception))

    def test_coordinates_inside_the_us(self):
        found = locate("41.8781, -87.6298")
        self.assertEqual(found.source, "coordinates")

    def test_coordinates_outside_the_us(self):
        with self.assertRaises(LocationError):
            locate("51.5074, -0.1278")

    def test_straight_line_chicago_to_denver_is_about_900_miles(self):
        miles = haversine_miles(41.8781, -87.6298, 39.7392, -104.9903)
        self.assertGreater(miles, 880)
        self.assertLess(miles, 960)


class RouteApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()

    def test_health(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["django"].startswith("6.1"))
        self.assertGreater(body["stations"], 1000)

    def test_missing_finish(self):
        response = self.client.get("/api/route/", {"start": "Chicago, IL"})
        self.assertEqual(response.status_code, 400)

    def test_post_json_plans_a_stop_on_a_mocked_road(self):
        route = {
            "distance_miles": 700,
            "duration_minutes": 640,
            "coordinates": [[-87.63, 41.88], [-87.63, 40.0], [-87.63, 38.0]],
            "calls": 1,
            "provider": "mock",
        }
        station = Station(
            id="1",
            name="Cheap Stop",
            address="I-55",
            city="Bloomington",
            state="IL",
            price=2.5,
            lat=40.0,
            lon=-87.63,
            location_source="test",
        )
        with patch("routing.services.planner.driving_route", return_value=route), patch(
            "routing.services.planner.get_index", return_value=StationIndex([station])
        ):
            response = self.client.post(
                "/api/route/",
                data=json.dumps({"start": "Chicago, IL", "finish": "Denver, CO"}),
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["feasible"])
        self.assertEqual(body["external_calls"]["routing"], 1)
        self.assertEqual(body["external_calls"]["geocoding"], 0)
        self.assertEqual(len(body["fuel_stops"]), 1)
        self.assertAlmostEqual(body["total_fuel_cost_usd"], 50.0, delta=1)
        self.assertIn("/map/", body["map_url"])
        map_response = self.client.get(f"/map/{body['map_id']}/")
        self.assertEqual(map_response.status_code, 200)
        self.assertContains(map_response, "Cheap Stop")

    def test_short_mocked_trip_costs_nothing(self):
        route = {
            "distance_miles": 180,
            "duration_minutes": 180,
            "coordinates": [[-87.63, 41.88], [-87.63, 40.5]],
            "calls": 1,
            "provider": "mock",
        }
        station = Station(
            id="9",
            name="Unused",
            address="I-55",
            city="Joliet",
            state="IL",
            price=4,
            lat=41.2,
            lon=-87.63,
            location_source="test",
        )
        with patch("routing.services.planner.driving_route", return_value=route), patch(
            "routing.services.planner.get_index", return_value=StationIndex([station])
        ):
            response = self.client.get("/api/route/", {"start": "Chicago, IL", "finish": "Denver, CO"})
        body = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body["fuel_stops"], [])
        self.assertEqual(body["total_fuel_cost_usd"], 0)

    def test_repeat_request_does_not_call_the_router_again(self):
        route = {
            "distance_miles": 180,
            "duration_minutes": 180,
            "coordinates": [[-87.63, 41.88], [-87.63, 40.5]],
            "calls": 1,
            "provider": "mock",
        }
        with patch("routing.services.planner.driving_route", return_value=route) as driving, patch(
            "routing.services.planner.get_index", return_value=StationIndex([])
        ):
            first = self.client.get("/api/route/", {"start": "Austin, TX", "finish": "Dallas, TX"})
            second = self.client.get("/api/route/", {"start": "Austin, TX", "finish": "Dallas, TX"})
        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()["cached"])
        self.assertTrue(second.json()["cached"])
        self.assertEqual(second.json()["external_calls"]["routing"], 0)
        self.assertEqual(driving.call_count, 1)


if __name__ == "__main__":
    unittest.main()
