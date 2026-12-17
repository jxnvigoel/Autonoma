# Navigation with login state (nav-shell)

On any page: `<div data-nav data-links="Home:/,Dashboard:/dashboard.html"></div>` and `<script src="/nav.js"></script>` (after api.js). Shows the signed-in email with "Log out" (calls /api/v1/auth/logout and clears the token) or a "Log in" link.
