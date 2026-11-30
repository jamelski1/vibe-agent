"""Held-out tests for feature-name-limit-everywhere. Never copied into the repository the agent sees."""
import unittest

from harborline.core import validation
from harborline.core.validation import Invalid


class NameLimitEverywhereTest(unittest.TestCase):
    def test_shared_limit_constant(self):
        self.assertEqual(validation.NAME_LIMIT, 40)

    def test_anchorage_rejects_a_long_name_and_names_the_record(self):
        from harborline.anchorage.service import AnchorageService
        service = AnchorageService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("anchorage name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_crew_rejects_a_long_name_and_names_the_record(self):
        from harborline.crew.service import CrewMemberService
        service = CrewMemberService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("crew member name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_berths_rejects_a_long_name_and_names_the_record(self):
        from harborline.berths.service import BerthService
        service = BerthService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("berth name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_cargo_rejects_a_long_name_and_names_the_record(self):
        from harborline.cargo.service import CargoLotService
        service = CargoLotService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("cargo lot name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_insurance_rejects_a_long_name_and_names_the_record(self):
        from harborline.insurance.service import PolicyService
        service = PolicyService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("policy name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_towage_rejects_a_long_name_and_names_the_record(self):
        from harborline.towage.service import TowJobService
        service = TowJobService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("tow job name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_permits_rejects_a_long_name_and_names_the_record(self):
        from harborline.permits.service import PermitService
        service = PermitService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("permit name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_buoys_rejects_a_long_name_and_names_the_record(self):
        from harborline.buoys.service import BuoyService
        service = BuoyService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("buoy name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_vessels_rejects_a_long_name_and_names_the_record(self):
        from harborline.vessels.service import VesselService
        service = VesselService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("vessel name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_tides_rejects_a_long_name_and_names_the_record(self):
        from harborline.tides.service import TideWindowService
        service = TideWindowService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("tide window name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_security_rejects_a_long_name_and_names_the_record(self):
        from harborline.security.service import PatrolService
        service = PatrolService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("patrol name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_waste_rejects_a_long_name_and_names_the_record(self):
        from harborline.waste.service import WasteCollectionService
        service = WasteCollectionService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("waste collection name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_moorings_rejects_a_long_name_and_names_the_record(self):
        from harborline.moorings.service import MooringService
        service = MooringService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("mooring name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_fuel_rejects_a_long_name_and_names_the_record(self):
        from harborline.fuel.service import FuelLotService
        service = FuelLotService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("fuel lot name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_charters_rejects_a_long_name_and_names_the_record(self):
        from harborline.charters.service import CharterService
        service = CharterService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("charter name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_storage_rejects_a_long_name_and_names_the_record(self):
        from harborline.storage.service import StorageSlotService
        service = StorageSlotService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("storage slot name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_dredging_rejects_a_long_name_and_names_the_record(self):
        from harborline.dredging.service import DredgeLotService
        service = DredgeLotService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("dredge lot name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_provisioning_rejects_a_long_name_and_names_the_record(self):
        from harborline.provisioning.service import ProvisionOrderService
        service = ProvisionOrderService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("provision order name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_slipway_rejects_a_long_name_and_names_the_record(self):
        from harborline.slipway.service import HauloutService
        service = HauloutService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("haul-out name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_pilotage_rejects_a_long_name_and_names_the_record(self):
        from harborline.pilotage.service import PilotJobService
        service = PilotJobService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("pilot job name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_lighting_rejects_a_long_name_and_names_the_record(self):
        from harborline.lighting.service import LightFixtureService
        service = LightFixtureService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("light fixture name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_inspections_rejects_a_long_name_and_names_the_record(self):
        from harborline.inspections.service import InspectionService
        service = InspectionService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("inspection name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_maintenance_rejects_a_long_name_and_names_the_record(self):
        from harborline.maintenance.service import WorkOrderService
        service = WorkOrderService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("work order name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)

    def test_ledger_rejects_a_long_name_and_names_the_record(self):
        from harborline.ledger.service import LedgerEntryService
        service = LedgerEntryService()
        with self.assertRaises(Invalid) as cm:
            service.register("x" * 41, 12.5, 1.0)
        self.assertIn("ledger entry name", str(cm.exception))
        self.assertEqual(service.register("x" * 40, 12.5, 1.0).name, "x" * 40)
        with self.assertRaises(Invalid):
            service.register("   ", 12.5, 1.0)
