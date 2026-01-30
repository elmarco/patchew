#!/usr/bin/env python3
#
# Copyright 2024 Red Hat, Inc.
#
# This work is licensed under the MIT License.  Please see the LICENSE file or
# http://opensource.org/licenses/MIT.

from django.contrib.auth.models import User, Group
from django.contrib.sites.models import Site
from allauth.socialaccount.models import SocialApp

from .patchewtest import PatchewTestCase, main


class SocialAuthTest(PatchewTestCase):
    def setUp(self):
        # Set up a test Site and SocialApp for Google OAuth
        self.site, _ = Site.objects.get_or_create(
            id=1, defaults={"domain": "testserver", "name": "Test"}
        )
        self.google_app = SocialApp.objects.create(
            provider="google",
            name="Google",
            client_id="test-client-id",
            secret="test-client-secret",
        )
        self.google_app.sites.add(self.site)

    def test_google_button_on_login_page(self):
        """Test that Google sign-in button appears on the login page."""
        resp = self.client.get("/login/")
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode("utf-8")
        self.assertIn("Sign in with Google", content)
        self.assertIn("/accounts/google/login/", content)

    def test_google_login_api_endpoint_exists(self):
        """Test that the Google login REST API endpoint is accessible."""
        resp = self.api_client.post(self.REST_BASE + "users/google/")
        # Without proper OAuth credentials, it should return 400 (bad request)
        # but not 404 (not found), proving the endpoint exists
        self.assertEqual(resp.status_code, 400)

    def test_allauth_google_login_accessible(self):
        """Test that allauth Google login URL is configured and accessible."""
        resp = self.client.get("/accounts/google/login/")
        # The endpoint exists and does not return 404
        self.assertNotEqual(resp.status_code, 404)
        # Either redirects to Google (302) or shows a sign-in confirmation page (200)
        self.assertIn(resp.status_code, [200, 302])

    def test_social_user_has_no_special_permissions(self):
        """Test that new users have no special permissions by default."""
        # Create a user as if they came from social auth
        user = User.objects.create_user(
            username="socialuser",
            email="social@example.com",
            password=None,  # Social users may not have a password
        )
        # Verify user has no special group memberships
        self.assertEqual(user.groups.count(), 0)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

        # Verify user is not in importers or testers groups
        importers = Group.objects.filter(name="importers").first()
        testers = Group.objects.filter(name="testers").first()

        if importers:
            self.assertNotIn(importers, user.groups.all())
        if testers:
            self.assertNotIn(testers, user.groups.all())


if __name__ == "__main__":
    main()
