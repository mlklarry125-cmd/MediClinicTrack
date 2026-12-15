# MediClinicTrack

MediClinicTrack is a clinic appointment and follow-up management prototype.

## Repository status

This repository currently contains the Supabase backend security and setup artefacts. The original static 3D website source was not available in the current working conversation when this backend work was performed, so the frontend has **not** yet been integrated or uploaded. Do not treat this repository as the complete application until the original source package is restored and reviewed.

## Supabase project

- Project: MediClinicTrack
- Project ref: hvtvwnmwkzalnyaiucsn
- Region: eu-west-1
- Project URL: https://hvtvwnmwkzalnyaiucsn.supabase.co
- Database: PostgreSQL 17

The browser application must use only the Supabase publishable key. Never put a service-role or secret key in frontend code, a public repository, or a `NEXT_PUBLIC_*` variable.

## Environment

Create a local `.env` from `.env.example` and supply the project's publishable key from Supabase Dashboard → Project Settings → API Keys.

Required values:
- `SUPABASE_URL`
- `SUPABASE_PUBLISHABLE_KEY`

Do not commit `.env`.

## Existing database model

- `profiles`: auth-linked user profile and role
- `clinics`: clinic directory
- `appointment_types`: appointment catalogue
- `appointments`: patient bookings and clinician assignment
- `follow_up_tasks`: follow-up workflow
- `audit_logs`: database audit events

Roles: `patient`, `receptionist`, `clinician`, `clinic_manager`, `system_admin`.

New sign-ups are assigned the `patient` role by the database auth-user trigger. Privileged roles must be granted by an authorised administrator; never accept a role supplied in user-editable sign-up metadata.

## Security notes

- RLS is enabled on all six public tables.
- Patients can read their own profile and appointments.
- Clinicians can access appointments assigned to them and clinic follow-up work within their clinic.
- Receptionists and clinic managers have clinic-scoped operational access.
- System administrators have cross-clinic administrative access.
- Audit events are written by database triggers. The log stores operation and changed field names, not clinical field values.
- Audit log rows cannot be inserted, updated or deleted directly by browser clients.

The SQL migration in `supabase/migrations` documents the security, seed and audit layer applied to the provisioned database. The original core table creation preceded this migration and must be captured as a separate baseline migration before a clean-room rebuild.

## Not yet completed

- Restore and review the original 3D frontend source.
- Connect its booking form to the Supabase client.
- Build and integrate registration, login and role-specific dashboard screens.
- Verify role policies using separate authenticated test accounts.
- Complete end-to-end browser tests before calling the system production-ready.
