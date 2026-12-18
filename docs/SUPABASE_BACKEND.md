# Supabase backend (alternative design)

> This was the original README, kept as a record. The submitted prototype is in `booking-system/` and uses SQLite. This backend is not connected to it.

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
- Policies are scoped by user, clinic and role.
- Privileged helper and trigger functions are isolated in the non-exposed `private` schema.
- Audit events are written by database triggers. The log stores operation and changed field names, not clinical field values.
- Audit log rows cannot be inserted, updated or deleted directly by browser clients.
- Supabase security, performance and health advisor checks currently return no findings at warning severity.

## Migration files

1. `20261215150000_security_seed_audit.sql` — role policies, demonstration clinic/catalogue and audit triggers.
2. `20261215160000_policy_hardening.sql` — removes overlapping legacy policies and moves privileged functions into `private`.
3. `20261215170000_split_operation_policies.sql` — separates read and write policies to remove redundant permissive policy overlaps.

The original core table creation preceded these migrations and must be captured as a separate baseline migration before a clean-room rebuild.

## Not yet completed

- Restore and review the original 3D frontend source.
- Connect its booking form to the Supabase client.
- Build and integrate registration, login and role-specific dashboard screens.
- Verify patient, receptionist, clinician, clinic-manager and system-admin permissions using separate authenticated test accounts.
- Complete end-to-end browser tests before calling the system production-ready.
