# PAMASMMA Google-only user access

## Login policy

- Ordinary users authenticate exclusively through Google OpenID Connect.
- A new Google identity must enter the temporary first-access digit `5` before starting Google sign-in.
- The digit is not requested again after that Google identity has been enrolled.
- Each ordinary account receives at most **two successful sign-ins over its lifetime**.
- A successful sign-in consumes one allowance. Failed Google verification does not.
- Refresh-token rotation and normal session use do not consume another allowance.
- The configured founder Google email maps to the existing founder principal and is exempt from the ordinary-user limit. The existing founder bootstrap-token route remains available and unchanged.
- Login counts are stored in PostgreSQL and updated atomically. Do not switch this feature to in-memory storage.

The one-digit enrollment value is a temporary admission gate, not a password or a strong security factor. Google verification remains mandatory. Keep IP-based rate limiting enabled and replace/disable the enrollment value when the controlled enrollment window closes.

## Google Cloud OAuth configuration

Use the existing Google OAuth Web application client configured for `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Add this additional authorized redirect URI:

`https://pamasmma-api-free.onrender.com/api/v1/auth/google/callback`

Set or verify the API environment variable:

`GOOGLE_AUTH_REDIRECT_URI=https://pamasmma-api-free.onrender.com/api/v1/auth/google/callback`

The existing Google Workspace integration may continue using its separate `GOOGLE_REDIRECT_URI`. Do not overwrite that callback.

Optional temporary enrollment setting:

`PAMASMMA_USER_ENROLLMENT_CODE=5`

The backend defaults to `5` while the temporary enrollment phase is active. After enrollment closes, rotate this value to a long random value or disable ordinary-user enrollment in a subsequent configuration change. Never place OAuth client secrets in frontend variables.

## Verification checklist

1. Apply migration `020` to the production PostgreSQL database.
2. Confirm Google OAuth client ID and secret are present on the API service.
3. Register the additional callback URI in Google Cloud Console.
4. Verify a new Google identity without the digit is rejected after callback.
5. Verify the first login with digit `5` creates the account with count 1.
6. Verify the second login succeeds with count 2 and no digit.
7. Verify a third login is denied.
8. Verify failed Google authentication and session refresh do not increment the counter.
9. Verify the founder account remains exempt.
