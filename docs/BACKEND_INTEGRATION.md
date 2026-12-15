# Backend integration checklist

## Authentication

Use Supabase Auth email/password methods:
- Registration: `supabase.auth.signUp({ email, password, options: { data: { full_name, phone } } })`
- Login: `supabase.auth.signInWithPassword({ email, password })`
- Logout: `supabase.auth.signOut()`
- Session: `supabase.auth.getSession()`

The database's `handle_new_user` trigger creates a profile and forces the initial role to `patient`. Do not allow the public sign-up form to set `role`, `clinic_id`, or `is_active`. Staff role assignment must be an administrator-only operation.

## Role routing

Read the authenticated user's row from `public.profiles` after login and route by the database-controlled role:

| Role | Dashboard | Scope |
|---|---|---|
| patient | My appointments | Own profile, bookings and follow-ups |
| receptionist | Reception | Clinic bookings, patient lookup and scheduling |
| clinician | Clinical schedule | Assigned appointments and clinic follow-ups |
| clinic_manager | Clinic management | Clinic operations, catalogue and audit log |
| system_admin | System administration | Cross-clinic administration |

Do not treat a hidden/disabled UI element as security. All access must be enforced by database RLS.

## Booking flow

1. Require an authenticated patient.
2. Load active clinics and appointment types.
3. Collect clinic, appointment type, date/time and optional reason.
4. Calculate the end time using the appointment type duration.
5. Insert into `appointments` with `patient_id = auth.uid()` and `status = 'requested'`.
6. Never allow a patient to set `clinician_id`, `internal_note`, or a privileged status.
7. Display the saved booking ID and current status from the database.

## Browser client

Install and pin `@supabase/supabase-js` in the actual frontend project, then initialise the client with `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`. Do not expose a service-role key.

## Required integration tests

Use separate test identities assigned by an administrator to each role. Verify:
- Patient A cannot read Patient B's profile, bookings or follow-up tasks.
- Patient cannot set another patient ID, clinician, internal note or confirmed status.
- Receptionist can manage bookings only in the assigned clinic.
- Clinician can see only assigned appointments and cannot change appointments assigned to another clinician.
- Clinic manager is limited to their clinic and cannot grant system-admin role.
- System administrator can administer across clinics.
- Every insert/update/delete on audited tables produces a metadata-only audit event.
- Anonymous users cannot access patient or staff data.

The current database has policy definitions for these roles, but role-by-role integration testing still requires test accounts and a running frontend. Do not mark these tests passed until they are executed.
