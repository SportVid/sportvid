# 0010 — Two-factor authentication with django-allauth (headless)

- Status: proposed
- Date: 2026-12-17
- Rules: T1, T13 (`ARCHITECTURE.md` Part B); amends the public-route list of T1; keeps ADR 0008
- Implementation: not started, on `feature/2fa`. Tracked in `docs/todos/BACKEND.md` › Auth and users.

## Context

Login is a password and a Django session (`user/login` in `backend/views/user.py`). There is no second factor, so a leaked password gives full access to a user's videos and results, and to every user's data for `admin` accounts.

Options considered:

- **Auth0 (hosted).** MFA is a paid feature ("Pro MFA") outside the Free plan, and community answers disagree on whether authenticator apps work on Free. Every login would go through an external processor in the US, which needs a data-processing agreement for a research platform. It would also replace our session login, the approval flow of ADR 0008 and the T1 route list with Auth0's hosted login.
- **Keycloak / Authentik (self-hosted identity server).** Free and complete, but one more service to run, patch and back up, for a single app with no need for single sign-on.
- **django-otp.** Only adds the code check; enrolment, recovery codes, rate limits and the pending-login step are ours to write.
- **django-allauth with `allauth.mfa`, our own `user/login` calling its functions (option B).** Keeps our API shape, but we would write the pending-login state machine ourselves, which is where 2FA implementations usually break.
- **django-allauth with `allauth.mfa` and `allauth.headless` (option A).** Runs inside the backend, free and maintained, ships the whole flow: TOTP, recovery codes, WebAuthn/passkeys, rate limits, re-authentication for sensitive actions, and a JSON API for single-page apps.

## Decision

1. Use **django-allauth** (`allauth`, `allauth.account`, `allauth.mfa`, `allauth.headless`) with `HEADLESS_ONLY = True`. The Vue frontend renders every screen; allauth serves no HTML.
2. **Login goes through allauth's headless browser API** (`/_allauth/browser/v1/auth/login`, then `/_allauth/browser/v1/auth/2fa/authenticate` when a factor is set up). Sessions stay Django sessions with the existing cookie and CSRF settings. `user/login` is **removed**, not kept next to it: a second login route would bypass the second factor.
3. Factors: `MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]` first; `"webauthn"` (security keys and passkeys) in a later step. Users manage them through allauth's headless account endpoints (set up, deactivate, regenerate recovery codes); deactivating needs a recent re-authentication.
4. **ADR 0008 stays in force.** Registration keeps using our `user/register` (inactive account, admin approval); allauth's own signup is closed in a custom account adapter (`is_open_for_signup` returns False). The adapter also makes an inactive account with the correct password answer with our `not_approved` error, and never reveals it otherwise.
5. Login is by **username** (`ACCOUNT_LOGIN_METHODS = {"username"}`), as today. allauth's login rate limits are switched on.
6. **T1 amendment:** the allauth headless routes under `/_allauth/browser/v1/` are the only routes outside `ApiView`/`api_function`. They are listed explicitly as an exception in the guard test, and allauth itself refuses unauthenticated access to its account endpoints. The public routes become `user/register`, `user/csrf`, `healthy` and the allauth login/2FA endpoints.
7. **T13 exception:** allauth's endpoints answer in allauth's format (`{"status": <http code>, "data"|"errors": …, "meta": …}`), not ours. Only the login and 2FA screens and `stores/user.js` talk to them; every other endpoint keeps T13. We do not wrap allauth's API.
8. **Rollout:**
   1. `feature/2fa`: implement and test on the local stack (opt-in 2FA, existing users unaffected).
   2. Merge into `develop` through a PR, then into `deploy-dev`; run `./manage.sh dev migrate` right after the deploy and test on the dev server.
   3. `deploy-prod` once dev is stable; run `./manage.sh prod migrate`.
   4. Later and separately: make 2FA required for `admin` accounts (and possibly `researcher`), with a grace period to set it up.

## Consequences

- New dependency `django-allauth[mfa]` and its migrations (allauth's account, mfa and session tables). Existing users and active sessions keep working; existing users have no allauth email records until they log in, which allauth handles.
- The frontend needs real work: the login flow in `stores/user.js` (password step, then code step), a code entry screen, and a 2FA section in the user settings, with en/de strings. This is more than the "trivial edits only" rule for `frontend/` allows and needs an owner.
- Tests that log in through `user/login` change: `tests/security/test_csrf.py`, `tests/accounts/`, `tests/characterization/authz/`, and the e2e client (`tests/e2e/sportvid_client.py`), which needs a test account without 2FA or a TOTP generator. New tests: password without code does not log in, wrong code is rejected, a recovery code works once, pending accounts still get `not_approved`, CSRF is enforced on the allauth routes, the guard test lists exactly the allauth exception.
- Losing a phone without recovery codes locks a user out. Admins need a way to reset a user's factors (Django admin or a management command, read-only by default with `--apply`).
- allauth can also verify email addresses at registration, which would close the separate "Email verification" TODO; that needs email settings, which the backend does not have yet.
- Lost: our own uniform error format on the login endpoints, and a little control over the login API's shape, in exchange for not writing security-critical flow code ourselves.
