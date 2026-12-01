"""Phase 7 tests of sign-in, notifications and permissions (Mohamed Almarzooqi).

BB-M1 to BB-M5 are black-box tests (equivalence classes, Table 6-1 of the test document);
WB-M1 to WB-M3 are white-box tests that run every branch of accounts/permissions.py (Table 7-3).
BB-M6 checks the CSRF protection of the forms with a client that enforces it (Table 6-1).
"""
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from datetime import date, timedelta

from django.test import Client, RequestFactory, TestCase
from django.urls import reverse

from accounts.models import Notification, User
from accounts.permissions import require_department, require_role, role_required
from accounts.sample_data import build_sample_world
from accounts.services import NotificationService
from resource_requests.models import Request

PASSWORD = "Correct-Pass-1"


class SignInBlackBoxTests(TestCase):
    """Classes of the sign-in form: right user and password; wrong password; unknown user; empty fields."""

    def setUp(self):
        self.w = build_sample_world()
        self.w.physics_rep.set_password(PASSWORD)
        self.w.physics_rep.save()

    def signed_in(self):
        return "_auth_user_id" in self.client.session

    def test_bb_m1_valid_username_and_password_sign_in(self):
        response = self.client.post(reverse("login"), {"username": "physics.rep", "password": PASSWORD})
        self.assertRedirects(response, reverse("home"))
        self.assertTrue(self.signed_in())

    def test_bb_m2_wrong_password_is_refused(self):
        response = self.client.post(reverse("login"), {"username": "physics.rep", "password": "wrong-password"})
        self.assertEqual(response.status_code, 200)  # the login page again
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(self.signed_in())

    def test_bb_m3_unknown_username_is_refused(self):
        response = self.client.post(reverse("login"), {"username": "nobody", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.signed_in())

    def test_bb_m4_empty_fields_are_refused(self):
        response = self.client.post(reverse("login"), {"username": "", "password": ""})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(self.signed_in())


class UnreadCountBlackBoxTests(TestCase):
    """Classes of the unread count: zero, one, many; then back to zero after marking all read."""

    def setUp(self):
        self.w = build_sample_world()

    def test_bb_m5_unread_count_zero_one_many_then_cleared(self):
        user = self.w.eng_coord
        counts = [NotificationService.unread_count(user)]
        NotificationService.notify([user], Notification.REQUEST_MADE, "Message 1")
        counts.append(NotificationService.unread_count(user))
        for number in range(2, 5):
            NotificationService.notify([user], Notification.REQUEST_MADE, f"Message {number}")
        counts.append(NotificationService.unread_count(user))
        NotificationService.mark_all_read(user)
        counts.append(NotificationService.unread_count(user))
        self.assertEqual(counts, [0, 1, 4, 0])


class PermissionWhiteBoxTests(TestCase):
    """Every branch of require_role and require_department, and every path of role_required."""

    def setUp(self):
        self.w = build_sample_world()
        self.factory = RequestFactory()

    def test_wb_m1_require_role_every_branch(self):
        with self.assertRaises(PermissionDenied):  # B1: not signed in
            require_role(AnonymousUser(), User.REPRESENTATIVE)
        with self.assertRaises(PermissionDenied):  # B2: signed in, role not allowed
            require_role(self.w.physics_coord, User.REPRESENTATIVE)
        require_role(self.w.physics_rep, User.REPRESENTATIVE)  # B3: one allowed role
        require_role(self.w.physics_coord, User.REPRESENTATIVE, User.COORDINATOR)  # B3: several allowed roles

    def test_wb_m2_require_department_both_branches(self):
        with self.assertRaisesMessage(PermissionDenied, "This belongs to another department."):  # B1
            require_department(self.w.physics_rep, self.w.engineering)
        require_department(self.w.physics_rep, self.w.physics)  # B2: same department passes

    def test_wb_m3_role_required_decorator_three_paths(self):
        @role_required(User.ADMINISTRATOR)
        def admin_only(request):
            return HttpResponse("ok")

        request = self.factory.get("/admin-only/")
        request.user = AnonymousUser()
        response = admin_only(request)  # P1: not signed in, sent to the login page
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("login")))

        request.user = self.w.physics_rep
        with self.assertRaises(PermissionDenied):  # P2: signed in, wrong role
            admin_only(request)

        request.user = self.w.admin
        self.assertEqual(admin_only(request).status_code, 200)  # P3: right role


class CsrfBlackBoxTests(TestCase):
    """The CSRF token of a form: missing or wrong (refused), the one the page gave (accepted)."""

    def setUp(self):
        self.w = build_sample_world()
        self.client = Client(enforce_csrf_checks=True)  # the default test client skips this check
        self.client.force_login(self.w.physics_rep)
        self.url = reverse("request_create", args=[self.w.scope.pk])
        self.data = {"quantity": 1, "purpose": "Teaching lab", "needed_by": date.today() + timedelta(days=30)}

    def test_bb_m6_token_missing_wrong_or_valid(self):
        self.assertEqual(self.client.post(self.url, self.data).status_code, 403)  # no token
        self.client.get(self.url)  # the page sets the CSRF cookie
        token = self.client.cookies["csrftoken"].value
        wrong = dict(self.data, csrfmiddlewaretoken="x" * len(token))
        self.assertEqual(self.client.post(self.url, wrong).status_code, 403)  # wrong token
        self.assertEqual(Request.objects.count(), 0)
        valid = dict(self.data, csrfmiddlewaretoken=token)
        self.assertEqual(self.client.post(self.url, valid).status_code, 302)  # the token from the page
        self.assertEqual(Request.objects.count(), 1)
