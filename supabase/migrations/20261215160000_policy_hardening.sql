-- Remove legacy overlapping permissive policies and move privileged helpers
-- out of the exposed public API schema.
begin;

drop policy if exists appointment_types_manage_managers on public.appointment_types;
drop policy if exists appointment_types_read_clinic on public.appointment_types;
drop policy if exists appointments_patient_create_own on public.appointments;
drop policy if exists appointments_patient_read_own_or_staff on public.appointments;
drop policy if exists appointments_staff_create on public.appointments;
drop policy if exists appointments_staff_update on public.appointments;
drop policy if exists audit_logs_manager_read on public.audit_logs;
drop policy if exists clinics_manage_admin on public.clinics;
drop policy if exists clinics_read_authenticated on public.clinics;
drop policy if exists followups_patient_read_own_or_staff on public.follow_up_tasks;
drop policy if exists followups_staff_create on public.follow_up_tasks;
drop policy if exists followups_staff_update on public.follow_up_tasks;
drop policy if exists profiles_manager_update_clinic on public.profiles;
drop policy if exists profiles_select_self_or_staff on public.profiles;
drop policy if exists profiles_update_self on public.profiles;

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

alter function public.current_app_role() set schema private;
alter function public.current_clinic_id() set schema private;
alter function public.is_clinic_staff() set schema private;
alter function public.is_clinic_manager() set schema private;
alter function public.guard_patient_appointment_insert() set schema private;
alter function public.guard_profile_security_fields() set schema private;
alter function public.handle_new_user() set schema private;
alter function public.set_updated_at() set schema private;

create or replace function private.current_app_role()
returns public.app_role language sql stable security definer set search_path = ''
as $$
  select p.role from public.profiles p
  where p.id = auth.uid() and p.is_active = true
$$;

create or replace function private.current_clinic_id()
returns uuid language sql stable security definer set search_path = ''
as $$
  select p.clinic_id from public.profiles p
  where p.id = auth.uid() and p.is_active = true
$$;

create or replace function private.is_clinic_staff()
returns boolean language sql stable security definer set search_path = ''
as $$
  select coalesce(private.current_app_role() in
    ('receptionist'::public.app_role,'clinician'::public.app_role,
     'clinic_manager'::public.app_role,'system_admin'::public.app_role), false)
$$;

create or replace function private.is_clinic_manager()
returns boolean language sql stable security definer set search_path = ''
as $$
  select coalesce(private.current_app_role() in
    ('clinic_manager'::public.app_role,'system_admin'::public.app_role), false)
$$;

create or replace function private.guard_patient_appointment_insert()
returns trigger language plpgsql security definer set search_path = ''
as $$
declare type_clinic uuid;
begin
  if not private.is_clinic_staff() then
    if new.patient_id <> auth.uid() then raise exception 'Patients may only create their own appointments'; end if;
    if new.status <> 'requested' then raise exception 'Patient appointments must begin as requested'; end if;
    if new.clinician_id is not null or new.internal_note is not null then
      raise exception 'Patients cannot assign clinicians or set internal notes';
    end if;
  end if;
  select t.clinic_id into type_clinic from public.appointment_types t
  where t.id = new.appointment_type_id and t.is_active = true;
  if type_clinic is null or type_clinic <> new.clinic_id then
    raise exception 'Appointment type must be active and belong to the selected clinic';
  end if;
  return new;
end;
$$;

create or replace function private.guard_profile_security_fields()
returns trigger language plpgsql security definer set search_path = ''
as $$
declare actor_role public.app_role;
begin
  actor_role := private.current_app_role();
  if auth.uid() = old.id then
    if new.role is distinct from old.role or new.clinic_id is distinct from old.clinic_id
       or new.is_active is distinct from old.is_active then
      raise exception 'Users cannot change their own role, clinic assignment, or active status';
    end if;
  elsif actor_role = 'clinic_manager'::public.app_role then
    if new.role = 'system_admin'::public.app_role then
      raise exception 'Clinic managers cannot assign system administrator privileges';
    end if;
  elsif actor_role <> 'system_admin'::public.app_role then
    raise exception 'Insufficient privileges to modify another profile';
  end if;
  return new;
end;
$$;

create or replace function private.handle_new_user()
returns trigger language plpgsql security definer set search_path = ''
as $$
begin
  insert into public.profiles (id, full_name, phone, role)
  values (new.id, coalesce(new.raw_user_meta_data->>'full_name',''),
          nullif(new.raw_user_meta_data->>'phone',''), 'patient'::public.app_role);
  return new;
end;
$$;

create or replace function private.set_updated_at()
returns trigger language plpgsql set search_path = ''
as $$ begin new.updated_at = now(); return new; end $$;

revoke all on schema private from public, anon;
grant usage on schema private to authenticated;

revoke all on function private.current_app_role() from public, anon;
revoke all on function private.current_clinic_id() from public, anon;
revoke all on function private.is_clinic_staff() from public, anon;
revoke all on function private.is_clinic_manager() from public, anon;
grant execute on function private.current_app_role() to authenticated;
grant execute on function private.current_clinic_id() to authenticated;
grant execute on function private.is_clinic_staff() to authenticated;
grant execute on function private.is_clinic_manager() to authenticated;

revoke all on function private.guard_patient_appointment_insert() from public, anon, authenticated;
revoke all on function private.guard_profile_security_fields() from public, anon, authenticated;
revoke all on function private.handle_new_user() from public, anon, authenticated;
revoke all on function private.set_updated_at() from public, anon, authenticated;

commit;
