import unittest

from routing.services.optimize import plan_fuel_stops


class Stop:
    def __init__(self, mile, price, name="Stop"):
        self.mile = mile
        self.price = price
        self.name = name


class OptimizerTests(unittest.TestCase):
    def test_full_tank_covers_a_short_trip(self):
        plan = plan_fuel_stops([Stop(100, 2.5)], 400)
        self.assertTrue(plan["feasible"])
        self.assertEqual(plan["stops"], [])
        self.assertEqual(plan["total_cost"], 0)
        self.assertAlmostEqual(plan["fuel_left_miles"], 100)

    def test_exact_tank_range_buys_nothing(self):
        plan = plan_fuel_stops([Stop(250, 3)], 500)
        self.assertTrue(plan["feasible"])
        self.assertEqual(plan["gallons_purchased"], 0)
        self.assertAlmostEqual(plan["fuel_left_miles"], 0)

    def test_buys_only_the_missing_gallons_at_the_cheap_stop(self):
        plan = plan_fuel_stops([Stop(400, 2, "cheap"), Stop(450, 5, "expensive")], 600)
        self.assertTrue(plan["feasible"])
        self.assertAlmostEqual(plan["total_cost"], 20)
        self.assertEqual(len(plan["stops"]), 1)
        self.assertEqual(plan["stops"][0]["candidate"].name, "cheap")
        self.assertAlmostEqual(plan["stops"][0]["gallons"], 10)

    def test_fills_at_the_cheap_stop_before_an_expensive_one(self):
        plan = plan_fuel_stops([Stop(200, 1, "cheap"), Stop(400, 4, "expensive")], 800)
        self.assertTrue(plan["feasible"])
        self.assertAlmostEqual(plan["total_cost"], 60)
        gallons = {stop["candidate"].name: stop["gallons"] for stop in plan["stops"]}
        self.assertAlmostEqual(gallons["cheap"], 20)
        self.assertAlmostEqual(gallons["expensive"], 10)

    def test_buys_less_at_the_expensive_stop_when_a_cheaper_one_is_ahead(self):
        plan = plan_fuel_stops([Stop(400, 5, "expensive"), Stop(800, 1, "cheap")], 1100)
        self.assertTrue(plan["feasible"])
        self.assertAlmostEqual(plan["total_cost"], 180)
        gallons = {stop["candidate"].name: stop["gallons"] for stop in plan["stops"]}
        self.assertAlmostEqual(gallons["expensive"], 30)
        self.assertAlmostEqual(gallons["cheap"], 30)

    def test_long_trip_uses_the_cheap_fuel_for_as_many_miles_as_the_tank_allows(self):
        plan = plan_fuel_stops(
            [Stop(400, 2, "early"), Stop(900, 4, "middle"), Stop(1400, 1, "late")],
            1600,
        )
        self.assertTrue(plan["feasible"])
        self.assertAlmostEqual(plan["total_cost"], 300)
        gallons = {round(stop["price"], 2): stop["gallons"] for stop in plan["stops"]}
        self.assertAlmostEqual(gallons[2], 40)
        self.assertAlmostEqual(gallons[4], 50)
        self.assertAlmostEqual(gallons[1], 20)
        self.assertAlmostEqual(plan["fuel_left_miles"], 0)

    def test_equal_prices_do_not_leave_paid_fuel_unused(self):
        plan = plan_fuel_stops([Stop(400, 3), Stop(700, 3)], 900)
        self.assertTrue(plan["feasible"])
        self.assertAlmostEqual(plan["total_cost"], 120)
        self.assertAlmostEqual(plan["gallons_purchased"] * 10, 400, places=2)

    def test_gap_larger_than_the_tank_is_rejected(self):
        plan = plan_fuel_stops([Stop(100, 3)], 1000)
        self.assertFalse(plan["feasible"])
        self.assertIn("500", plan["message"])
        self.assertIsNone(plan["total_cost"])


if __name__ == "__main__":
    unittest.main()
