-- MediClinicTrack: security, demo catalogue and audit layer.
-- Prerequisite: the six core public tables and app_role enum already exist.
-- This migration is idempotent for the policies, triggers and demonstration seed.

begin;

with demo_clinic as (
  insert into public.clinics (name, address, is_active)
  select 'MediClinicTrack Demonstration Clinic',
         'Demonstration address — replace with the participating clinic address',
         true
  where not exists (
    select 1 from public.clinics where name = 'MediClinicTrack Demonstration Clinic'
  )
  returning id
), clinic_ref as (
  select id from demo_clinic
  union all
  select id from public.clinics
  where name = 'MediClinicTrack Demonstration Clinic'
  limit 1
)
insert into public.appointment_types
  (clinic_id, name, description, duration_minutes, requires_approval, is_active)
select c.id, v.name, v.description, v.duration, true, true
from clinic_ref c
cross join (values
 ('General consultation','Routine appointment with a clinician.',30),
 ('Follow-up consultation','Review after a previous consultation.',20),
 ('Health assessment','General health assessment appointment.',45),
 ('Telehealth consultation','Remote consultation demonstration appointment.',30)
) as v(name, description, duration)
where not exists (
  select 1 from public.appointment_types t
  where t.clinic_id = c.id and t.name = v.name
);

-- Profiles: users see their own record; clinic staff see profiles in their clinic.
drop policy if exists profiles_select_scoped on public.profiles;
create policy profiles_select_scoped on public.profiles
for select to authenticated
using (
  id = (select auth.uid())
  or (public.is_clinic_staff() and clinic_id = (select public.current_clinic_id()))
  or public.current_app_role() = 'system_admin'
);

drop policy if exists profiles_update_scoped on public.profiles;
create policy profiles_update_scoped on public.profiles
for update to authenticated
using (
  id = (select auth.uid())
  or (
    public.current_app_role() in ('clinic_manager','system_admin')
    and (public.current_app_role() = 'system_admin' or clinic_id = (select public.current_clinic_id()))
  )
)
with check (
  id = (select auth.uid())
  or (
    public.current_app_role() in ('clinic_manager','system_admin')
    and (public.current_app_role() = 'system_admin' or clinic_id = (select public.current_clinic_id()))
  )
);

-- Clinic directory and appointment catalogue.
drop policy if exists clinics_select_active on public.clinics;
create policy clinics_select_active on public.clinics
for select to authenticated
using (is_active = true or public.current_app_role() in ('clinic_manager','system_admin'));

drop policy if exists clinics_update_managers on public.clinics;
create policy clinics_update_managers on public.clinics
for update to authenticated
using (
  public.current_app_role() = 'system_admin'
  or (public.current_app_role() = 'clinic_manager' and id = (select public.current_clinic_id()))
)
with check (
  public.current_app_role() = 'system_admin'
  or (public.current_app_role() = 'clinic_manager' and id = (select public.current_clinic_id()))
);

drop policy if exists appointment_types_select_active on public.appointment_types;
create policy appointment_types_select_active on public.appointment_types
for select to authenticated
using (is_active = true or public.current_app_role() in ('receptionist','clinician','clinic_manager','system_admin'));

drop policy if exists appointment_types_manage_staff on public.appointment_types;
create policy appointment_types_manage_staff on public.appointment_types
for all to authenticated
using (
  public.current_app_role() = 'system_admin'
  or (public.current_app_role() in ('clinic_manager','receptionist') and clinic_id = (select public.current_clinic_id()))
)
with check (
  public.current_app_role() = 'system_admin'
  or (public.current_app_role() in ('clinic_manager','receptionist') and clinic_id = (select public.current_clinic_id()))
);

-- Appointment visibility and mutation.
drop policy if exists appointments_select_scoped on public.appointments;
create policy appointments_select_scoped on public.appointments
for select to authenticated
using (
  patient_id = (select auth.uid())
  or clinician_id = (select auth.uid())
  or (
    public.current_app_role() in ('receptionist','clinic_manager')
    and clinic_id = (select public.current_clinic_id())
  )
  or public.current_app_role() = 'system_admin'
);

drop policy if exists appointments_insert_scoped on public.appointments;
create policy appointments_insert_scoped on public.appointments
for insert to authenticated
with check (
  (patient_id = (select auth.uid()) and status = 'requested' and clinic_id is not null)
  or (public.is_clinic_staff() and clinic_id = (select public.current_clinic_id()))
  or public.current_app_role() = 'system_admin'
);

drop policy if exists appointments_update_staff on public.appointments;
create policy appointments_update_staff on public.appointments
for update to authenticated
using (
  public.current_app_role() = 'system_admin'
  or (
    public.current_app_role() in ('receptionist','clinician','clinic_manager')
    and clinic_id = (select public.current_clinic_id())
    and (public.current_app_role() <> 'clinician' or clinician_id = (select auth.uid()))
  )
)
with check (
  public.current_app_role() = 'system_admin'
  or (
    public.current_app_role() in ('receptionist','clinician','clinic_manager')
    and clinic_id = (select public.current_clinic_id())
    and (public.current_app_role() <> 'clinician' or clinician_id = (select auth.uid()))
  )
);

-- Follow-up access is patient-owned or scoped to assigned clinic staff.
drop policy if exists follow_up_select_scoped on public.follow_up_tasks;
create policy follow_up_select_scoped on public.follow_up_tasks
for select to authenticated
using (
  patient_id = (select auth.uid())
  or assigned_to = (select auth.uid())
  or public.current_app_role() = 'system_admin'
  or (
    public.current_app_role() in ('receptionist','clinician','clinic_manager')
    and exists (
      select 1 from public.profiles p
      where p.id = follow_up_tasks.patient_id
        and p.clinic_id = (select public.current_clinic_id())
    )
  )
);

drop policy if exists follow_up_manage_staff on public.follow_up_tasks;
create policy follow_up_manage_staff on public.follow_up_tasks
for all to authenticated
using (
  public.current_app_role() = 'system_admin'
  or (
    public.current_app_role() in ('receptionist','clinician','clinic_manager')
    and exists (
      select 1 from public.profiles p
      where p.id = follow_up_tasks.patient_id
        and p.clinic_id = (select public.current_clinic_id())
    )
  )
)
with check (
  public.current_app_role() = 'system_admin'
  or (
    public.current_app_role() in ('receptionist','clinician','clinic_manager')
    and exists (
      select 1 from public.profiles p
      where p.id = follow_up_tasks.patient_id
        and p.clinic_id = (select public.current_clinic_id())
    )
  )
);

-- Audit events are readable only by clinic managers and system administrators.
drop policy if exists audit_logs_select_managers on public.audit_logs;
create policy audit_logs_select_managers on public.audit_logs
for select to authenticated
using (public.current_app_role() in ('clinic_manager','system_admin'));

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

create or replace function private.capture_audit_event()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_actor uuid := auth.uid();
  v_entity_id text;
  v_changed text[];
begin
  if tg_op = 'INSERT' then
    v_entity_id := to_jsonb(new)->>'id';
    v_changed := array(select jsonb_object_keys(to_jsonb(new)));
  elsif tg_op = 'UPDATE' then
    v_entity_id := to_jsonb(new)->>'id';
    select coalesce(array_agg(k order by k), array[]::text[])
      into v_changed
    from (
      select n.key as k
      from jsonb_each(to_jsonb(new)) n
      join jsonb_each(to_jsonb(old)) o using (key)
      where n.value is distinct from o.value
    ) changed;
  else
    v_entity_id := to_jsonb(old)->>'id';
    v_changed := array(select jsonb_object_keys(to_jsonb(old)));
  end if;

  insert into public.audit_logs(actor_id, action, entity_table, entity_id, metadata)
  values (
    v_actor, tg_op, tg_table_name, v_entity_id,
    jsonb_build_object('changed_fields', to_jsonb(v_changed), 'source', 'database_trigger')
  );

  if tg_op = 'DELETE' then return old; end if;
  return new;
end;
$$;
revoke all on function private.capture_audit_event() from public, anon, authenticated;

drop trigger if exists audit_appointments on public.appointments;
create trigger audit_appointments after insert or update or delete on public.appointments
for each row execute function private.capture_audit_event();

drop trigger if exists audit_follow_up_tasks on public.follow_up_tasks;
create trigger audit_follow_up_tasks after insert or update or delete on public.follow_up_tasks
for each row execute function private.capture_audit_event();

drop trigger if exists audit_profiles on public.profiles;
create trigger audit_profiles after insert or update or delete on public.profiles
for each row execute function private.capture_audit_event();

drop trigger if exists audit_clinics on public.clinics;
create trigger audit_clinics after insert or update or delete on public.clinics
for each row execute function private.capture_audit_event();

drop trigger if exists audit_appointment_types on public.appointment_types;
create trigger audit_appointment_types after insert or update or delete on public.appointment_types
for each row execute function private.capture_audit_event();

revoke insert, update, delete on public.audit_logs from anon, authenticated;

commit;
