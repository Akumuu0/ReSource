"""Phase 7 tests of requests and search (Mohammad Alsuwaidi).

BB-A1 to BB-A7 are black-box tests of the request quantity and the needed-by date: one value per
equivalence class plus both edges of the valid class (Table 6-3 of the test document).
WB-A1 to WB-A5 are white-box tests: the four paths of RequestService.check_units and every filter
branch of AssetService.search (Table 7-5).
BB-A8 posts the request form page (Table 6-3); WB-A6 runs every branch of AssetService.update_draft (Table 7-5).
"""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.urls import reverse

from accounts.common import BusinessRuleError
from accounts.sample_data import build_sample_world
from resource_requests.models import Request
from resource_requests.services import RequestService

from .models import Asset, Category
from .services import AssetService

TODAY = date.today()
NEXT_MONTH = TODAY + timedelta(days=30)


class RequestQuantityAndDateBlackBoxTests(TestCase):
    """The sample oscilloscope A-2026-0412 has 2 free units."""

    def setUp(self):
        self.w = build_sample_world()

    def submit(self, quantity=1, needed_by=NEXT_MONTH):
        return RequestService.submit(self.w.physics_rep, self.w.scope, quantity, "Teaching lab", needed_by)

    # quantity: below 1 (invalid) | 1 to 2 (valid) | above 2 (invalid)
    def test_bb_a1_zero_units_is_refused(self):
        with self.assertRaisesMessage(BusinessRuleError, "Quantity must be at least 1."):
            self.submit(quantity=0)

    def test_bb_a2_one_unit_lower_boundary_is_accepted(self):
        self.assertEqual(self.submit(quantity=1).state, Request.SUBMITTED)

    def test_bb_a3_all_free_units_upper_boundary_is_accepted(self):
        self.assertEqual(self.submit(quantity=2).state, Request.SUBMITTED)

    def test_bb_a4_one_more_than_the_free_units_is_refused(self):
        with self.assertRaisesMessage(BusinessRuleError, "Only 2 units of A-2026-0412 are available."):
            self.submit(quantity=3)

    # needed-by date: before today (invalid) | today or later (valid)
    def test_bb_a5_yesterday_is_refused(self):
        with self.assertRaisesMessage(BusinessRuleError, "The needed-by date cannot be in the past."):
            self.submit(needed_by=TODAY - timedelta(days=1))

    def test_bb_a6_today_boundary_is_accepted(self):
        self.assertEqual(self.submit(needed_by=TODAY).state, Request.SUBMITTED)

    def test_bb_a7_next_year_is_accepted(self):
        self.assertEqual(self.submit(needed_by=TODAY + timedelta(days=365)).state, Request.SUBMITTED)


class UnitCheckAndSearchWhiteBoxTests(TestCase):
    def setUp(self):
        self.w = build_sample_world()
        furniture = Category.objects.create(name="Furniture", keywords="chair,desk")
        self.chair = AssetService.register(self.w.physics_coord, {
            "name": "Office chair", "description": "Mesh office chair", "category": furniture,
            "condition": "Good", "tags": "", "quantity": 4, "estimated_value": Decimal("450"),
            "weight_kg": Decimal("12"),
        })  # stays a Draft

    # check_units: three decisions in a row give four paths (P1 to P4)
    def test_wb_a1_asset_not_available(self):
        with self.assertRaisesMessage(BusinessRuleError, f"{self.chair.code} is not available (it is Draft)."):
            RequestService.check_units(self.chair, 1)

    def test_wb_a2_quantity_below_one(self):
        with self.assertRaisesMessage(BusinessRuleError, "Quantity must be at least 1."):
            RequestService.check_units(self.w.scope, -1)

    def test_wb_a3_quantity_above_the_free_units(self):
        with self.assertRaisesMessage(BusinessRuleError, "Only 2 units"):
            RequestService.check_units(self.w.scope, 5)

    def test_wb_a4_all_checks_pass(self):
        self.assertIsNone(RequestService.check_units(self.w.scope, 2))

    def test_wb_a5_every_filter_branch(self):
        def codes(**filters):
            return [asset.code for asset in AssetService.search(**filters)]

        found = ["A-2026-0412"]
        self.assertEqual(codes(), found)  # no filter given
        self.assertEqual(codes(keyword="OSCILLO"), found)  # keyword, any letter case
        self.assertEqual(codes(keyword="two-channel"), found)  # keyword in the description
        self.assertEqual(codes(keyword="A-2026-0412"), found)  # keyword is the code
        self.assertEqual(codes(category=self.w.lab), found)
        self.assertEqual(codes(condition="Good"), found)
        self.assertEqual(codes(department=self.w.engineering), found)
        self.assertEqual(codes(keyword="chair"), [])  # the chair is a draft, so search never shows it
        self.assertEqual(Asset.objects.filter(state=Asset.DRAFT).count(), 1)


class RequestFormPageBlackBoxTests(TestCase):
    """The request form page: a valid request, too many units, and 0 units."""

    def setUp(self):
        self.w = build_sample_world()
        self.client.force_login(self.w.physics_rep)
        self.url = reverse("request_create", args=[self.w.scope.pk])

    def post(self, quantity):
        return self.client.post(self.url, {"quantity": quantity, "purpose": "Teaching lab", "needed_by": NEXT_MONTH})

    def test_bb_a8_form_valid_too_many_and_zero(self):
        response = self.post(3)  # more than the 2 free units: the form is shown again
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Only 2 units of A-2026-0412 are available.")
        response = self.post(0)  # below 1: a form error
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors["quantity"])
        self.assertEqual(Request.objects.count(), 0)
        response = self.post(2)  # valid: saved, then the request page opens
        req = Request.objects.get()
        self.assertRedirects(response, reverse("request_detail", args=[req.pk]))
        self.assertEqual((req.state, req.quantity), (Request.SUBMITTED, 2))


class UpdateDraftWhiteBoxTests(TestCase):
    """AssetService.update_draft: not the owning coordinator | not a draft | a draft is edited."""

    def setUp(self):
        self.w = build_sample_world()
        furniture = Category.objects.create(name="Furniture", keywords="chair,desk")
        self.chair = AssetService.register(self.w.physics_coord, {
            "name": "Office chair", "description": "Mesh office chair", "category": furniture,
            "condition": "Good", "tags": "", "quantity": 4, "estimated_value": Decimal("450"),
            "weight_kg": Decimal("12"),
        })

    def test_wb_a6_every_branch(self):
        with self.assertRaises(PermissionDenied):  # B1: coordinator of another department
            AssetService.update_draft(self.w.eng_coord, self.chair, {"quantity": 5})
        with self.assertRaisesMessage(BusinessRuleError, "Only draft assets can be edited."):  # B2: published
            AssetService.update_draft(self.w.eng_coord, self.w.scope, {"quantity": 5})
        AssetService.update_draft(self.w.physics_coord, self.chair, {"quantity": 5, "condition": "Fair"})  # B3
        self.chair.refresh_from_db()
        self.assertEqual((self.chair.quantity, self.chair.condition, self.chair.state), (5, "Fair", Asset.DRAFT))
        self.assertEqual(self.chair.events.last().action, "Edited")
